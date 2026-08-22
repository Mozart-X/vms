"""
SMS gateway integration.

The gateway is deliberately generic: you paste an API token + endpoint into the
Notifications screen and pick which query/body parameter names your provider
expects. Nothing here is provider-specific beyond the defaults.

Until a token is saved the provider stays on "console", meaning every message is
written to SMSLog with status ``simulated`` and printed to the log - so the whole
reminder pipeline can be tested end to end without spending credits.
"""
import logging

from django.utils import timezone

from .models import ActivityLog, AlertRecipient, SMSLog, SMSSettings, Vehicle
from .services import build_message, doc_status, expiry_rows, log

logger = logging.getLogger('fleet')

try:
    import requests
except ImportError:  # pragma: no cover - requests ships with the env, guard anyway
    requests = None


# --------------------------------------------------------------------------
# Low level send
# --------------------------------------------------------------------------
def normalise_phone(phone):
    return ''.join(ch for ch in str(phone or '') if ch.isdigit() or ch == '+').strip()


def send_sms(phone, message, *, settings_obj=None, vehicle=None, document=None,
             stage=SMSLog.STAGE_MANUAL, dedupe_key=''):
    """Send one message. Always returns the SMSLog row it created."""
    cfg = settings_obj or SMSSettings.load()
    phone = normalise_phone(phone)

    if not phone:
        return SMSLog.objects.create(
            phone='', message=message, status=SMSLog.STATUS_FAILED, stage=stage,
            provider_response='No phone number supplied.', vehicle=vehicle,
            document=document, dedupe_key=dedupe_key,
        )

    # ---- dry run: no token / disabled / console provider -----------------
    if not cfg.is_live:
        if not cfg.enabled:
            reason = 'Automatic reminders are switched off'
        elif not cfg.api_token.strip():
            reason = 'No API token configured yet'
        elif cfg.provider == SMSSettings.PROVIDER_CONSOLE:
            reason = 'Provider is set to "Log only"'
        elif not cfg.api_url.strip():
            reason = 'No gateway URL configured'
        else:
            reason = 'Gateway configuration is incomplete'
        logger.info('[SMS simulated -> %s] %s (%s)', phone, message, reason)
        return SMSLog.objects.create(
            phone=phone, message=message, status=SMSLog.STATUS_SIMULATED, stage=stage,
            provider_response=f'{reason} - message logged, not sent.',
            vehicle=vehicle, document=document, dedupe_key=dedupe_key,
        )

    if requests is None:
        return SMSLog.objects.create(
            phone=phone, message=message, status=SMSLog.STATUS_FAILED, stage=stage,
            provider_response='The "requests" package is not installed.',
            vehicle=vehicle, document=document, dedupe_key=dedupe_key,
        )

    payload = {
        cfg.token_param: cfg.api_token.strip(),
        cfg.to_param: phone,
        cfg.message_param: message,
    }
    if cfg.sender_id.strip() and cfg.sender_param:
        payload[cfg.sender_param] = cfg.sender_id.strip()
    payload.update(cfg.parsed_extra_params())

    status = SMSLog.STATUS_FAILED
    response_text = ''
    try:
        if cfg.http_method.upper() == 'GET':
            resp = requests.get(cfg.api_url.strip(), params=payload, timeout=20)
        else:
            resp = requests.post(cfg.api_url.strip(), data=payload, timeout=20)
        response_text = f'HTTP {resp.status_code}: {resp.text[:800]}'
        if 200 <= resp.status_code < 300:
            status = SMSLog.STATUS_SENT
    except Exception as exc:  # network errors, DNS, timeouts, bad URL
        response_text = f'{type(exc).__name__}: {exc}'
        logger.warning('SMS send to %s failed: %s', phone, response_text)

    return SMSLog.objects.create(
        phone=phone, message=message, status=status, stage=stage,
        provider_response=response_text, vehicle=vehicle, document=document,
        dedupe_key=dedupe_key,
    )


# --------------------------------------------------------------------------
# Expiry reminder run
# --------------------------------------------------------------------------
def _bucket(cfg, doc, today, expired):
    """Repeat-reminder bucket, so a document nags every N days, not daily.

    The bucket is anchored to the day *this* document entered its current
    stage, rather than to the global calendar:

      * warning stage  -> expiry - alert_days (first day it counts as expiring)
      * expired stage  -> expiry + 1          (first day it counts as expired)

    That way the first reminder of a stage and every repeat land a full
    cadence apart. Anchoring to the calendar instead let a document that
    entered a stage mid-cycle get nagged on two consecutive days at the cycle
    boundary. (The single warn->expired handover message is separate: it is a
    different stage, so notify-on-expiry still fires it the day expiry passes.)

    Repeat off -> one bucket forever, i.e. notify once per expiry+stage+phone.
    """
    if not cfg.repeat_reminders or not doc.expiry_date:
        return 0
    if expired:
        stage_start = doc.expiry_date.toordinal() + 1
    else:
        stage_start = doc.expiry_date.toordinal() - cfg.alert_days
    return (today.toordinal() - stage_start) // max(cfg.repeat_every_days, 1)


def collect_due_alerts(cfg=None, today=None):
    """Which (recipient, document) reminders are due right now.

    Skips anything already sent for the same document + expiry date + stage +
    repeat bucket, so running the command twice in a day sends nothing twice.
    """
    cfg = cfg or SMSSettings.load()
    today = today or timezone.localdate()

    recipients = list(AlertRecipient.objects.filter(is_active=True))
    pending = []

    for row in expiry_rows(today=today, alert_days=cfg.alert_days):
        state, days, doc, vehicle = row['status'], row['days'], row['document'], row['vehicle']
        if state == Vehicle.STATUS_ACTIVE or state == 'unset':
            continue
        if state == Vehicle.STATUS_EXPIRED and not cfg.notify_on_expiry:
            continue

        expired = state == Vehicle.STATUS_EXPIRED
        stage = SMSLog.STAGE_EXPIRED if expired else SMSLog.STAGE_WARN
        bucket = _bucket(cfg, doc, today, expired)
        message = build_message(cfg.message_template, vehicle, doc, state, days)

        targets = []
        for rec in recipients:
            if state == Vehicle.STATUS_EXPIRED and not rec.receive_expired:
                continue
            if state == Vehicle.STATUS_EXPIRING and not rec.receive_expiring:
                continue
            targets.append(rec.phone)
        if cfg.notify_driver and vehicle.driver_phone:
            targets.append(vehicle.driver_phone)

        for phone in dict.fromkeys(normalise_phone(p) for p in targets if p):
            key = f'{doc.id}|{doc.expiry_date}|{stage}|{phone}|{bucket}'
            if SMSLog.objects.filter(dedupe_key=key).exists():
                continue
            pending.append({
                'phone': phone, 'message': message, 'vehicle': vehicle,
                'document': doc, 'stage': stage, 'dedupe_key': key,
                'days': days, 'status': state,
            })
    return pending


def run_expiry_alerts(cfg=None, today=None, dry_run=False, user=None):
    """Send every due reminder. Returns a summary dict."""
    cfg = cfg or SMSSettings.load()
    today = today or timezone.localdate()

    summary = {
        'checked_at': timezone.localtime().strftime('%Y-%m-%d %H:%M'),
        'due': 0, 'sent': 0, 'failed': 0, 'simulated': 0, 'skipped': 0,
        'enabled': cfg.enabled, 'live': cfg.is_live, 'dry_run': dry_run,
        'messages': [],
    }

    if not cfg.enabled and not dry_run:
        summary['note'] = 'Automatic reminders are switched off in Notification settings.'
        return summary

    pending = collect_due_alerts(cfg, today)
    summary['due'] = len(pending)

    if dry_run:
        summary['messages'] = [
            {'phone': p['phone'], 'text': p['message'], 'vehicle': p['vehicle'].veh_no,
             'status': 'preview'}
            for p in pending[:50]
        ]
        return summary

    limit = cfg.daily_send_limit or 200
    for item in pending:
        if summary['sent'] + summary['simulated'] + summary['failed'] >= limit:
            summary['skipped'] += 1
            continue
        entry = send_sms(
            item['phone'], item['message'], settings_obj=cfg, vehicle=item['vehicle'],
            document=item['document'], stage=item['stage'], dedupe_key=item['dedupe_key'],
        )
        if entry.status == SMSLog.STATUS_SENT:
            summary['sent'] += 1
        elif entry.status == SMSLog.STATUS_SIMULATED:
            summary['simulated'] += 1
        else:
            summary['failed'] += 1
        summary['messages'].append({
            'phone': entry.phone, 'text': entry.message,
            'vehicle': item['vehicle'].veh_no, 'status': entry.status,
        })
        log(
            item['vehicle'], ActivityLog.ACTION_SMS, entity='sms',
            entity_label=item['document'].doc_type.name,
            note=f'Reminder {entry.status} to {entry.phone}: {item["message"][:120]}',
            user=user,
        )

    cfg.last_run_at = timezone.now()
    cfg.last_run_summary = (
        f'{summary["due"]} due / {summary["sent"]} sent / '
        f'{summary["simulated"]} logged / {summary["failed"]} failed'
    )
    cfg.save(update_fields=['last_run_at', 'last_run_summary'])
    return summary
