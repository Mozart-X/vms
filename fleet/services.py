"""
Business logic shared by the API, the Excel export and the alert command.

Three jobs live here:
  1. Turning expiry dates into a status/label (the single source of truth for
     the dashboard counters, table colouring and SMS reminders).
  2. Recording *what changed* on every save, so the edit screen doubles as a
     history keeper (ActivityLog + DocumentRenewal).
  3. Serialising vehicles to the JSON shape the frontend consumes.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db.models import Prefetch
from django.utils import timezone

from . import nepali_date as bs
from .models import (
    ActivityLog,
    Attachment,
    DocumentRenewal,
    DocumentType,
    SMSSettings,
    Tyre,
    TyreChange,
    Vehicle,
    VehicleDocument,
)

STATUS_ACTIVE = Vehicle.STATUS_ACTIVE
STATUS_EXPIRING = Vehicle.STATUS_EXPIRING
STATUS_EXPIRED = Vehicle.STATUS_EXPIRED


# --------------------------------------------------------------------------
# Parsing helpers
# --------------------------------------------------------------------------
def parse_date(value):
    """Accept '', None, 'YYYY-MM-DD' or a date/datetime. Return date or None."""
    if value in (None, '', 'null'):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_decimal(value):
    if value in (None, '', 'null'):
        return None
    try:
        return Decimal(str(value).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        return None


def parse_int(value):
    if value in (None, '', 'null'):
        return None
    try:
        return int(float(str(value).replace(',', '').strip()))
    except (TypeError, ValueError):
        return None


def clean_str(value, limit=None):
    text = '' if value is None else str(value).strip()
    return text[:limit] if limit else text


def iso(value):
    return value.isoformat() if value else ''


def bs_iso(value):
    """AD date -> Bikram Sambat 'YYYY-MM-DD', or '' if there is no date."""
    return bs.bs_string(value)


def bs_long(value):
    """AD date -> '23 Shrawan 2083', or '' if there is no date."""
    return bs.describe(value, 'long')


def parse_date_either(ad_value, bs_value=None):
    """Prefer the AD field; fall back to a Bikram Sambat date if that is what
    the caller supplied. Lets the API accept either calendar."""
    parsed = parse_date(ad_value)
    if parsed:
        return parsed
    if bs_value:
        return bs.ad_from_bs_string(bs_value)
    return None


# --------------------------------------------------------------------------
# Status helpers
# --------------------------------------------------------------------------
def doc_status(expiry, alert_days, today=None):
    """('unset'|'active'|'expiring'|'expired', days_left_or_None)"""
    if not expiry:
        return 'unset', None
    today = today or timezone.localdate()
    days = (expiry - today).days
    if days < 0:
        return STATUS_EXPIRED, days
    if days <= alert_days:
        return STATUS_EXPIRING, days
    return STATUS_ACTIVE, days


def days_phrase(days):
    """Human wording used in SMS text and tooltips."""
    if days is None:
        return 'no date set'
    if days < 0:
        n = abs(days)
        return f'expired {n} day{"s" if n != 1 else ""} ago'
    if days == 0:
        return 'expires today'
    return f'{days} day{"s" if days != 1 else ""} left'


def days_phrase_np(days):
    """days_phrase() in Nepali, Devanagari digits - for messages in Nepali.

    Carries the expired / expiring distinction on its own, so a single template
    reads correctly both when a document has already lapsed and when it is only
    approaching expiry:
        -29 -> '२९ दिन अगावै सकिएको'   (expired 29 days ago)
          0 -> 'आज म्याद सकिँदै'         (expires today)
          4 -> '४ दिन बाँकी'            (4 days left)
    """
    if days is None:
        return 'मिति तोकिएको छैन'
    if days < 0:
        return f'{bs.to_devanagari(abs(days))} दिन अगावै सकिएको'
    if days == 0:
        return 'आज म्याद सकिँदै'
    return f'{bs.to_devanagari(days)} दिन बाँकी'


def vehicle_status(vehicle, today=None, documents=None):
    """The single worst state across this vehicle's documents - used for the
    status badge on each row, where only one label fits."""
    today = today or timezone.localdate()
    docs = documents if documents is not None else list(vehicle.documents.all())
    worst = STATUS_ACTIVE
    for doc in docs:
        state, _ = doc_status(doc.expiry_date, doc.alert_days, today)
        if state == STATUS_EXPIRED:
            return STATUS_EXPIRED
        if state == STATUS_EXPIRING:
            worst = STATUS_EXPIRING
    return worst


def vehicle_doc_states(vehicle, today=None, documents=None):
    """Every state present across this vehicle's documents.

    A lorry can have an expired tax *and* a pollution sticker due next week.
    Both need doing, so both must be visible - which is why the dashboard
    counts and filters work off this rather than off the single worst state.
    """
    today = today or timezone.localdate()
    docs = documents if documents is not None else list(vehicle.documents.all())
    return {doc_status(d.expiry_date, d.alert_days, today)[0] for d in docs}


def vehicle_matches_scope(vehicle, scope, today=None):
    """Does this vehicle belong in the given dashboard bucket?"""
    states = vehicle_doc_states(vehicle, today)
    if scope == STATUS_EXPIRED:
        return STATUS_EXPIRED in states
    if scope == STATUS_EXPIRING:
        return STATUS_EXPIRING in states
    if scope == STATUS_ACTIVE:
        return not (states & {STATUS_EXPIRED, STATUS_EXPIRING})
    return True


# --------------------------------------------------------------------------
# Queryset
# --------------------------------------------------------------------------
def vehicle_queryset():
    """Vehicle queryset with everything the serialiser touches pre-loaded."""
    return (
        Vehicle.objects.all()
        .prefetch_related(
            Prefetch('documents', queryset=VehicleDocument.objects.select_related('doc_type')),
            Prefetch('tyres', queryset=Tyre.objects.all()),
            Prefetch('attachments', queryset=Attachment.objects.all()),
        )
    )


def active_document_types():
    return list(DocumentType.objects.filter(is_active=True))


# --------------------------------------------------------------------------
# Serialisation
# --------------------------------------------------------------------------
def serialize_document(doc, today=None):
    state, days = doc_status(doc.expiry_date, doc.alert_days, today)
    return {
        'id': doc.id,
        'code': doc.doc_type.code,
        'name': doc.doc_type.name,
        'short_name': doc.doc_type.short_name,
        'order': doc.doc_type.order,
        'document_number': doc.document_number,
        'issued_by': doc.issued_by,
        'renewal_date': iso(doc.renewal_date),
        'expiry_date': iso(doc.expiry_date),
        'renewal_date_bs': bs_iso(doc.renewal_date),
        'expiry_date_bs': bs_iso(doc.expiry_date),
        'expiry_date_bs_long': bs_long(doc.expiry_date),
        'amount': str(doc.amount) if doc.amount is not None else '',
        'notes': doc.notes,
        'status': state,
        'days_left': days,
        'days_phrase': days_phrase(days),
        'alert_days': doc.alert_days,
        'renewal_count': doc.renewals.count(),
    }


def serialize_tyre(tyre):
    return {
        'id': tyre.id,
        'position': tyre.position,
        'serial_number': tyre.serial_number,
        'brand': tyre.brand,
        'size': tyre.size,
        'fitted_date': iso(tyre.fitted_date),
        'fitted_date_bs': bs_iso(tyre.fitted_date),
        'fitted_km': tyre.fitted_km if tyre.fitted_km is not None else '',
        'removed_date': iso(tyre.removed_date),
        'removed_date_bs': bs_iso(tyre.removed_date),
        'removed_km': tyre.removed_km if tyre.removed_km is not None else '',
        'status': tyre.status,
        'status_display': tyre.get_status_display(),
        'price': str(tyre.price) if tyre.price is not None else '',
        'notes': tyre.notes,
        'run_km': tyre.run_km,
        'label': tyre.label,
    }


def serialize_attachment(att):
    return {
        'id': att.id,
        'url': att.file.url if att.file else '',
        'name': att.file.name.rsplit('/', 1)[-1] if att.file else '',
        'caption': att.caption,
        'is_image': att.is_image,
        'uploaded_at': timezone.localtime(att.uploaded_at).strftime('%Y-%m-%d %H:%M'),
        'uploaded_by': att.uploaded_by.username if att.uploaded_by else '',
    }


def serialize_log(entry):
    return {
        'id': entry.id,
        'action': entry.action,
        'action_display': entry.get_action_display(),
        'entity': entry.entity,
        'entity_label': entry.entity_label,
        'field': entry.field,
        'old_value': entry.old_value,
        'new_value': entry.new_value,
        'note': entry.note,
        'summary': entry.summary,
        'user': entry.user.username if entry.user else 'system',
        'created_at': timezone.localtime(entry.created_at).strftime('%Y-%m-%d %H:%M'),
    }


def serialize_vehicle(vehicle, today=None, include_detail=False):
    today = today or timezone.localdate()
    docs = list(vehicle.documents.all())
    docs.sort(key=lambda d: (d.doc_type.order, d.doc_type.name))
    tyres = list(vehicle.tyres.all())

    data = {
        'id': vehicle.id,
        'veh_no': vehicle.veh_no,
        'model': vehicle.model,
        'chassis': vehicle.chassis,
        'engine': vehicle.engine,
        'driver_name': vehicle.driver_name,
        'driver_phone': vehicle.driver_phone,
        'driver_licence': vehicle.driver_licence,
        'driver_licence_expiry': iso(vehicle.driver_licence_expiry),
        'driver_licence_expiry_bs': bs_iso(vehicle.driver_licence_expiry),
        'owner_name': vehicle.owner_name,
        'odometer_km': vehicle.odometer_km if vehicle.odometer_km is not None else '',
        'remarks': vehicle.remarks,
        'is_active': vehicle.is_active,
        'status': vehicle_status(vehicle, today, docs),
        'documents': {d.doc_type.code: serialize_document(d, today) for d in docs},
        'tyre_count': sum(1 for t in tyres if t.status == Tyre.STATUS_ACTIVE),
        'tyre_total': len(tyres),
        'attachment_count': len(vehicle.attachments.all()),
        'updated_at': timezone.localtime(vehicle.updated_at).strftime('%Y-%m-%d %H:%M'),
        'created_at': timezone.localtime(vehicle.created_at).strftime('%Y-%m-%d %H:%M'),
        'created_by': vehicle.created_by.username if vehicle.created_by else '',
    }

    if include_detail:
        data['tyres'] = [serialize_tyre(t) for t in tyres]
        data['tyre_changes'] = [
            serialize_tyre_change(c) for c in
            vehicle.tyre_changes.select_related('recorded_by')[:60]
        ]
        data['attachments'] = [serialize_attachment(a) for a in vehicle.attachments.all()]
        data['logs'] = [serialize_log(entry) for entry in vehicle.logs.all()[:60]]
        data['renewals'] = [
            {
                'document': r.document.doc_type.name,
                'previous_expiry': iso(r.previous_expiry_date),
                'previous_expiry_bs': bs_iso(r.previous_expiry_date),
                'renewal_date': iso(r.renewal_date),
                'renewal_date_bs': bs_iso(r.renewal_date),
                'expiry_date': iso(r.expiry_date),
                'expiry_date_bs': bs_iso(r.expiry_date),
                'amount': str(r.amount) if r.amount is not None else '',
                'note': r.note,
                'recorded_at': timezone.localtime(r.recorded_at).strftime('%Y-%m-%d %H:%M'),
                'recorded_by': r.recorded_by.username if r.recorded_by else '',
            }
            for r in DocumentRenewal.objects.filter(document__vehicle=vehicle)
            .select_related('document__doc_type', 'recorded_by')[:60]
        ]
    return data


# --------------------------------------------------------------------------
# Dashboard counters
# --------------------------------------------------------------------------
def dashboard_counts(vehicles=None, today=None):
    today = today or timezone.localdate()
    vehicles = vehicles if vehicles is not None else list(vehicle_queryset())
    counts = {'total': 0, 'active': 0, 'expiring': 0, 'expired': 0, 'retired': 0}
    for v in vehicles:
        # Retired vehicles are set aside: they don't count toward the fleet
        # total or the expiry buckets, only their own tally.
        if not v.is_active:
            counts['retired'] += 1
            continue
        counts['total'] += 1
        states = vehicle_doc_states(v, today)
        # Buckets deliberately overlap: a vehicle with an expired tax and a
        # pollution sticker due next week is counted in both, so neither job
        # gets hidden behind the other. They therefore need not sum to total.
        if STATUS_EXPIRED in states:
            counts['expired'] += 1
        if STATUS_EXPIRING in states:
            counts['expiring'] += 1
        if not (states & {STATUS_EXPIRED, STATUS_EXPIRING}):
            counts['active'] += 1
    return counts


# --------------------------------------------------------------------------
# Audit trail
# --------------------------------------------------------------------------
FIELD_LABELS = {
    'veh_no': 'Vehicle Number',
    'model': 'Model',
    'chassis': 'Chassis Number',
    'engine': 'Engine Number',
    'driver_name': 'Driver Name',
    'driver_phone': 'Driver Phone',
    'driver_licence': 'Driver Licence',
    'driver_licence_expiry': 'Licence Expiry',
    'owner_name': 'Owner',
    'odometer_km': 'Odometer (km)',
    'remarks': 'Remarks',
    'is_active': 'Vehicle Active',
    'document_number': 'Document No.',
    'issued_by': 'Issued By',
    'renewal_date': 'Renewal Date',
    'expiry_date': 'Expiry Date',
    'amount': 'Amount',
    'notes': 'Notes',
    'position': 'Position',
    'serial_number': 'Serial No.',
    'brand': 'Brand',
    'size': 'Size',
    'fitted_date': 'Fitted Date',
    'fitted_km': 'Fitted km',
    'removed_date': 'Removed Date',
    'removed_km': 'Removed km',
    'status': 'Status',
    'price': 'Price',
}


def display_value(value):
    if value is None or value == '':
        return ''
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def log(vehicle, action, entity='', entity_label='', field='', old=None, new=None,
        note='', user=None):
    """Write one audit entry. ``vehicle`` may be None for system-level events."""
    return ActivityLog.objects.create(
        vehicle=vehicle,
        vehicle_label=vehicle.veh_no if vehicle else '',
        action=action,
        entity=entity,
        entity_label=entity_label,
        field=FIELD_LABELS.get(field, field),
        old_value=display_value(old),
        new_value=display_value(new),
        note=note,
        user=user if (user and user.is_authenticated) else None,
    )


def apply_changes(instance, updates, *, vehicle, entity, entity_label, user, note=''):
    """Assign ``updates`` onto ``instance``, logging every real change.

    Returns the list of changed field names (empty when nothing moved).
    """
    changed = []
    for field, new_value in updates.items():
        old_value = getattr(instance, field)
        if old_value == new_value:
            continue
        # Treat '' and None as equivalent so blank inputs don't spam the log.
        if (old_value in (None, '')) and (new_value in (None, '')):
            continue
        setattr(instance, field, new_value)
        changed.append(field)
        log(
            vehicle, ActivityLog.ACTION_UPDATED, entity=entity, entity_label=entity_label,
            field=field, old=old_value, new=new_value, note=note, user=user,
        )
    return changed


def serialize_tyre_change(change):
    return {
        'id': change.id,
        'position': change.position,
        'old_label': change.old_label,
        'new_label': change.new_label,
        'old_tyre_id': change.old_tyre_id,
        'new_tyre_id': change.new_tyre_id,
        'changed_date': iso(change.changed_date),
        'changed_date_bs': bs_iso(change.changed_date),
        'odometer_km': change.odometer_km if change.odometer_km is not None else '',
        'run_km': change.run_km,
        'reason': change.reason,
        'reason_display': change.get_reason_display(),
        'outcome': change.old_tyre_outcome,
        'outcome_display': change.get_old_tyre_outcome_display(),
        'narration': change.narration,
        'cost': str(change.cost) if change.cost is not None else '',
        'recorded_at': timezone.localtime(change.recorded_at).strftime('%Y-%m-%d %H:%M'),
        'recorded_by': change.recorded_by.username if change.recorded_by else '',
    }


def change_tyre(vehicle, old_tyre, *, changed_date, odometer_km=None, reason='worn',
                outcome=TyreChange.OUTCOME_SCRAPPED, narration='', cost=None,
                new_tyre_data=None, user=None):
    """Retire ``old_tyre`` and fit its replacement in the same position.

    ``new_tyre_data`` may be None when a tyre is taken off with nothing fitted
    back yet. Returns the TyreChange record.
    """
    position = old_tyre.position if old_tyre else (new_tyre_data or {}).get('position', '')
    # Snapshot the old tyre's name before anything below renames it, so the
    # history says what it was called when it came off.
    old_label = old_tyre.label if old_tyre else ''
    run_km = None

    if old_tyre:
        if odometer_km is not None and old_tyre.fitted_km is not None:
            run_km = max(odometer_km - old_tyre.fitted_km, 0)
        old_tyre.removed_date = changed_date
        if odometer_km is not None:
            old_tyre.removed_km = odometer_km
        old_tyre.status = (Tyre.STATUS_SPARE if outcome == TyreChange.OUTCOME_SPARE
                           else Tyre.STATUS_REMOVED)
        # A tyre kept as a spare is no longer on this position.
        if outcome == TyreChange.OUTCOME_SPARE and old_tyre.position:
            old_tyre.position = f'Spare (was {old_tyre.position})'[:40]
        old_tyre.save()

    new_tyre = None
    if new_tyre_data:
        new_tyre = Tyre.objects.create(
            vehicle=vehicle,
            position=position,
            serial_number=clean_str(new_tyre_data.get('serial_number'), 80),
            brand=clean_str(new_tyre_data.get('brand'), 80),
            size=clean_str(new_tyre_data.get('size'), 40),
            fitted_date=changed_date,
            fitted_km=odometer_km,
            status=Tyre.STATUS_ACTIVE,
            price=parse_decimal(new_tyre_data.get('price')),
            notes=clean_str(new_tyre_data.get('notes')),
        )

    change = TyreChange.objects.create(
        vehicle=vehicle,
        position=position,
        old_tyre=old_tyre,
        new_tyre=new_tyre,
        old_label=old_label,
        new_label=new_tyre.label if new_tyre else '',
        changed_date=changed_date,
        odometer_km=odometer_km,
        run_km=run_km,
        reason=reason,
        old_tyre_outcome=outcome,
        narration=narration,
        cost=cost,
        recorded_by=user if (user and user.is_authenticated) else None,
    )

    detail = change.get_reason_display()
    if run_km is not None:
        detail += f', ran {run_km} km'
    log(
        vehicle, ActivityLog.ACTION_UPDATED, entity='tyre',
        entity_label=position or 'Tyre change', field='Tyre changed',
        old=change.old_label, new=change.new_label or 'not replaced',
        note=f'{detail}. {narration}'.strip(), user=user,
    )
    return change


def record_renewal(document, *, previous_renewal, previous_expiry, note, user, amount=None):
    """Called when a document's expiry date moves - keeps renewal history."""
    DocumentRenewal.objects.create(
        document=document,
        previous_renewal_date=previous_renewal,
        previous_expiry_date=previous_expiry,
        renewal_date=document.renewal_date,
        expiry_date=document.expiry_date,
        amount=amount if amount is not None else document.amount,
        note=note,
        recorded_by=user if (user and user.is_authenticated) else None,
    )
    log(
        document.vehicle, ActivityLog.ACTION_RENEWED, entity='document',
        entity_label=document.doc_type.name, field='expiry_date',
        old=previous_expiry, new=document.expiry_date, note=note, user=user,
    )


# --------------------------------------------------------------------------
# Expiry report (used by the export and the alert command)
# --------------------------------------------------------------------------
def expiry_rows(today=None, alert_days=None, include_unset=False):
    """Flat list of (vehicle, document, status, days) sorted by urgency.

    Dormant (retired / written-off) vehicles are skipped: a flood-swept lorry
    should not keep generating tax-renewal reminders.
    """
    today = today or timezone.localdate()
    rows = []
    for vehicle in vehicle_queryset().filter(is_active=True):
        for doc in vehicle.documents.all():
            limit = alert_days if alert_days is not None else doc.alert_days
            state, days = doc_status(doc.expiry_date, limit, today)
            if state == 'unset' and not include_unset:
                continue
            rows.append({
                'vehicle': vehicle,
                'document': doc,
                'status': state,
                'days': days,
            })
    rows.sort(key=lambda r: (r['days'] if r['days'] is not None else 10 ** 6))
    return rows


def build_message(template, vehicle, document, state, days):
    """Render an SMS body. Unknown placeholders are left alone, never crash."""
    mapping = {
        'veh_no': vehicle.veh_no,
        'vehicle': vehicle.veh_no,
        'model': vehicle.model or '-',
        'document': document.doc_type.name,
        'doc': document.doc_type.short_name or document.doc_type.name,
        'expiry': iso(document.expiry_date) or 'not set',
        'renewal': iso(document.renewal_date) or 'not set',
        # Bikram Sambat forms, for messages written in Nepali dates
        'expiry_bs': bs_iso(document.expiry_date) or 'not set',
        'expiry_np': bs_long(document.expiry_date) or 'not set',
        'renewal_bs': bs_iso(document.renewal_date) or 'not set',
        'today_bs': bs_iso(today_local()),
        'days': days_phrase(days),
        'days_left': '' if days is None else str(days),
        'state': 'has EXPIRED' if state == STATUS_EXPIRED else 'expires',
        'status': state,
        # --- Nepali (Devanagari) forms, for messages written in Nepali ---
        # These carry the expired-vs-expiring distinction themselves, so one
        # template reads correctly for both cases without any {if} logic.
        'expiry_npd': bs.describe(document.expiry_date, 'np') or 'मिति तोकिएको छैन',
        'renewal_npd': bs.describe(document.renewal_date, 'np') or '-',
        'today_npd': bs.describe(today_local(), 'np'),
        'days_np': days_phrase_np(days),
        'days_left_np': '' if days is None else bs.to_devanagari(abs(days)),
        'state_np': 'सकिसकेको' if state == STATUS_EXPIRED else 'सकिँदै',
        'driver': vehicle.driver_name or '-',
        'driver_phone': vehicle.driver_phone or '-',
        'today': iso(today_local()),
    }
    text = template or SMSSettings.DEFAULT_TEMPLATE
    for key, value in mapping.items():
        text = text.replace('{' + key + '}', str(value))
    return text.strip()


def today_local():
    return timezone.localdate()
