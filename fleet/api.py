"""
JSON endpoints consumed by the dashboard.

Everything the frontend does goes through here. Payloads that carry files are
sent as multipart/form-data with the JSON body in a ``payload`` field; the rest
are plain JSON.
"""
import json
import logging
from datetime import timedelta

from django.conf import settings as django_settings
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import nepali_date as bs
from . import services as svc
from .exports import workbook_response
from .models import (
    ActivityLog,
    AlertRecipient,
    Attachment,
    DocumentType,
    SMSLog,
    SMSSettings,
    Tyre,
    TyreChange,
    Vehicle,
    VehicleDocument,
)
from .sms import run_expiry_alerts, send_sms

logger = logging.getLogger('fleet')
User = get_user_model()

ALLOWED_UPLOAD_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.pdf')


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def ok(**payload):
    return JsonResponse({'ok': True, **payload})


def fail(message, status=400, **extra):
    return JsonResponse({'ok': False, 'error': message, **extra}, status=status)


def body(request):
    """JSON body, whether posted as raw JSON or as a multipart ``payload`` field."""
    if request.POST.get('payload'):
        raw = request.POST['payload']
    else:
        raw = request.body.decode('utf-8') or '{}'
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def is_admin(user):
    return bool(user.is_superuser or user.is_staff)


def admin_required(view):
    def wrapper(request, *args, **kwargs):
        if not is_admin(request.user):
            return fail('Access denied - administrator rights required.', status=403)
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


# --------------------------------------------------------------------------
# Bootstrap
# --------------------------------------------------------------------------
@login_required
@require_GET
def bootstrap(request):
    """Everything the page needs once, on load."""
    doc_types = svc.active_document_types()
    cfg = SMSSettings.load()
    return ok(
        user={
            'username': request.user.username,
            'display': request.user.get_full_name() or request.user.username,
            'is_admin': is_admin(request.user),
        },
        doc_types=[
            {
                'code': dt.code, 'name': dt.name, 'short_name': dt.short_name,
                'order': dt.order, 'show_in_table': dt.show_in_table,
                'alert_days': dt.alert_days,
                'default_validity_months': dt.default_validity_months,
            }
            for dt in doc_types
        ],
        alert_days=cfg.alert_days or django_settings.VMS_ALERT_DAYS,
        tyre_positions=TYRE_POSITION_SUGGESTIONS,
        tyre_reasons=[{'value': v, 'label': l} for v, l in TyreChange.REASON_CHOICES],
        tyre_outcomes=[{'value': v, 'label': l} for v, l in TyreChange.OUTCOME_CHOICES],
        sms={'enabled': cfg.enabled, 'live': cfg.is_live,
             'recipients': AlertRecipient.objects.filter(is_active=True).count(),
             'failures_recent': SMSLog.objects.filter(
                 status=SMSLog.STATUS_FAILED,
                 created_at__gte=timezone.now() - timedelta(days=3)).count()},
        nepali_calendar=bs.browser_payload(),
        today={'ad': timezone.localdate().isoformat(),
               'bs': svc.bs_iso(timezone.localdate()),
               'bs_long': svc.bs_long(timezone.localdate())},
    )


TYRE_POSITION_SUGGESTIONS = [
    'Front Left', 'Front Right',
    'Rear Left Outer', 'Rear Left Inner', 'Rear Right Outer', 'Rear Right Inner',
    'Middle Left Outer', 'Middle Left Inner', 'Middle Right Outer', 'Middle Right Inner',
    'Spare 1', 'Spare 2',
]


# --------------------------------------------------------------------------
# Vehicles - read
# --------------------------------------------------------------------------
@login_required
@require_GET
def vehicle_list(request):
    today = timezone.localdate()
    term = (request.GET.get('q') or '').strip()
    scope = (request.GET.get('scope') or 'all').lower()

    qs = svc.vehicle_queryset()
    if term:
        qs = qs.filter(
            Q(veh_no__icontains=term) | Q(model__icontains=term)
            | Q(driver_name__icontains=term) | Q(driver_phone__icontains=term)
            | Q(chassis__icontains=term) | Q(engine__icontains=term)
            | Q(tyres__serial_number__icontains=term)
        ).distinct()

    all_vehicles = list(svc.vehicle_queryset())          # counters ignore filters
    vehicles = list(qs)
    if scope == 'retired':
        # The one view that shows retired vehicles - everything else hides them.
        vehicles = [v for v in vehicles if not v.is_active]
    else:
        vehicles = [v for v in vehicles if v.is_active]
        if scope in (Vehicle.STATUS_ACTIVE, Vehicle.STATUS_EXPIRING, Vehicle.STATUS_EXPIRED):
            vehicles = [v for v in vehicles if svc.vehicle_matches_scope(v, scope, today)]

    return ok(
        counts=svc.dashboard_counts(all_vehicles, today),
        vehicles=[svc.serialize_vehicle(v, today) for v in vehicles],
        scope=scope,
        query=term,
    )


@login_required
@require_GET
def vehicle_detail(request, pk):
    try:
        vehicle = svc.vehicle_queryset().get(pk=pk)
    except Vehicle.DoesNotExist:
        return fail('Vehicle not found.', status=404)
    return ok(vehicle=svc.serialize_vehicle(vehicle, include_detail=True))


# --------------------------------------------------------------------------
# Vehicles - write
# --------------------------------------------------------------------------
VEHICLE_TEXT_FIELDS = {
    'model': 120, 'chassis': 80, 'engine': 80, 'driver_name': 120,
    'driver_phone': 20, 'driver_licence': 60, 'owner_name': 120,
}


def _vehicle_updates(data):
    updates = {}
    for field, limit in VEHICLE_TEXT_FIELDS.items():
        if field in data:
            updates[field] = svc.clean_str(data.get(field), limit)
    if 'remarks' in data:
        updates['remarks'] = svc.clean_str(data.get('remarks'))
    if 'driver_licence_expiry' in data or 'driver_licence_expiry_bs' in data:
        updates['driver_licence_expiry'] = svc.parse_date_either(
            data.get('driver_licence_expiry'), data.get('driver_licence_expiry_bs'))
    if 'odometer_km' in data:
        updates['odometer_km'] = svc.parse_int(data.get('odometer_km'))
    if 'is_active' in data:
        updates['is_active'] = bool(data.get('is_active'))
    return updates


def _save_documents(vehicle, doc_payload, user, note, *, creating):
    """Create/update the vehicle's documents, recording renewals and changes."""
    if not isinstance(doc_payload, dict):
        return
    types = {dt.code: dt for dt in DocumentType.objects.all()}

    for code, values in doc_payload.items():
        dt = types.get(code)
        if not dt or not isinstance(values, dict):
            continue

        doc, created = VehicleDocument.objects.get_or_create(vehicle=vehicle, doc_type=dt)
        previous_renewal, previous_expiry = doc.renewal_date, doc.expiry_date

        updates = {
            'document_number': svc.clean_str(values.get('document_number'), 80),
            'issued_by': svc.clean_str(values.get('issued_by'), 120),
            'renewal_date': svc.parse_date_either(
                values.get('renewal_date'), values.get('renewal_date_bs')),
            'expiry_date': svc.parse_date_either(
                values.get('expiry_date'), values.get('expiry_date_bs')),
            'amount': svc.parse_decimal(values.get('amount')),
            'notes': svc.clean_str(values.get('notes')),
        }
        # Only send keys the client actually supplied (quick-renew sends a
        # subset). A BS-only date counts as supplying the AD field.
        supplied = set(values)
        if 'renewal_date_bs' in supplied:
            supplied.add('renewal_date')
        if 'expiry_date_bs' in supplied:
            supplied.add('expiry_date')
        updates = {k: v for k, v in updates.items() if k in supplied}

        if created and not any(v not in (None, '') for v in updates.values()):
            # Nothing entered for this document type - keep the empty shell,
            # it is what the form binds to next time.
            doc.save()
            continue

        if creating or created:
            for field, value in updates.items():
                setattr(doc, field, value)
            doc.save()
            if doc.expiry_date:
                svc.log(
                    vehicle, ActivityLog.ACTION_CREATED, entity='document',
                    entity_label=dt.name, field='expiry_date', old='', new=doc.expiry_date,
                    note=note, user=user,
                )
            continue

        changed = svc.apply_changes(
            doc, updates, vehicle=vehicle, entity='document',
            entity_label=dt.name, user=user, note=note,
        )
        if changed:
            doc.save()
        if 'expiry_date' in changed and doc.expiry_date:
            svc.record_renewal(
                doc, previous_renewal=previous_renewal, previous_expiry=previous_expiry,
                note=note or 'Updated from the vehicle form.', user=user,
            )


def _save_tyres(vehicle, tyre_payload, user, note):
    """Sync the tyre list: update by id, create new ones, delete the removed."""
    if not isinstance(tyre_payload, list):
        return
    existing = {t.id: t for t in vehicle.tyres.all()}
    seen = set()

    for row in tyre_payload:
        if not isinstance(row, dict):
            continue
        updates = {
            'position': svc.clean_str(row.get('position'), 40),
            'serial_number': svc.clean_str(row.get('serial_number'), 80),
            'brand': svc.clean_str(row.get('brand'), 80),
            'size': svc.clean_str(row.get('size'), 40),
            'fitted_date': svc.parse_date_either(
                row.get('fitted_date'), row.get('fitted_date_bs')),
            'fitted_km': svc.parse_int(row.get('fitted_km')),
            'removed_date': svc.parse_date_either(
                row.get('removed_date'), row.get('removed_date_bs')),
            'removed_km': svc.parse_int(row.get('removed_km')),
            'status': (row.get('status') or Tyre.STATUS_ACTIVE),
            'price': svc.parse_decimal(row.get('price')),
            'notes': svc.clean_str(row.get('notes')),
        }
        if updates['status'] not in dict(Tyre.STATUS_CHOICES):
            updates['status'] = Tyre.STATUS_ACTIVE

        # Skip completely blank rows the user left behind in the form.
        if not any(v not in (None, '', Tyre.STATUS_ACTIVE) for v in updates.values()):
            if not updates['position'] and not updates['serial_number']:
                continue

        tyre_id = svc.parse_int(row.get('id'))
        if tyre_id and tyre_id in existing:
            tyre = existing[tyre_id]
            seen.add(tyre_id)
            changed = svc.apply_changes(
                tyre, updates, vehicle=vehicle, entity='tyre',
                entity_label=tyre.label, user=user, note=note,
            )
            if changed:
                tyre.save()
        else:
            tyre = Tyre.objects.create(vehicle=vehicle, **updates)
            seen.add(tyre.id)
            svc.log(
                vehicle, ActivityLog.ACTION_CREATED, entity='tyre',
                entity_label=tyre.label,
                note=note or f'Tyre added ({tyre.label})', user=user,
            )

    for tyre_id, tyre in existing.items():
        if tyre_id not in seen:
            label = tyre.label
            tyre.delete()
            svc.log(
                vehicle, ActivityLog.ACTION_DELETED, entity='tyre', entity_label=label,
                note=note or f'Tyre record removed ({label})', user=user,
            )


def _save_attachments(request, vehicle, user):
    files = request.FILES.getlist('photos')
    max_bytes = django_settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    saved, rejected = 0, []
    for upload in files:
        name = (upload.name or '').lower()
        if not name.endswith(ALLOWED_UPLOAD_EXT):
            rejected.append(f'{upload.name} (unsupported type)')
            continue
        if upload.size > max_bytes:
            rejected.append(f'{upload.name} (over {django_settings.MAX_UPLOAD_SIZE_MB} MB)')
            continue
        att = Attachment.objects.create(
            vehicle=vehicle, file=upload,
            uploaded_by=user if user.is_authenticated else None,
        )
        saved += 1
        svc.log(
            vehicle, ActivityLog.ACTION_CREATED, entity='photo',
            entity_label=att.file.name.rsplit('/', 1)[-1],
            note='Attachment uploaded', user=user,
        )
    return saved, rejected


@login_required
@require_POST
@transaction.atomic
def vehicle_save(request, pk=None):
    data = body(request)
    user = request.user
    note = svc.clean_str(data.get('change_note'))

    veh_no = svc.clean_str(data.get('veh_no'), 40).upper()
    if not veh_no:
        return fail('Vehicle Number is required.')

    creating = pk is None
    if creating:
        if Vehicle.objects.filter(veh_no__iexact=veh_no).exists():
            return fail(f'Vehicle {veh_no} already exists.')
        vehicle = Vehicle(veh_no=veh_no, created_by=user if user.is_authenticated else None)
        for field, value in _vehicle_updates(data).items():
            setattr(vehicle, field, value)
        try:
            vehicle.save()
        except IntegrityError:
            return fail(f'Vehicle {veh_no} already exists.')
        svc.log(
            vehicle, ActivityLog.ACTION_CREATED, entity='vehicle', entity_label=veh_no,
            note=note or 'Vehicle registered.', user=user,
        )
    else:
        try:
            vehicle = Vehicle.objects.get(pk=pk)
        except Vehicle.DoesNotExist:
            return fail('Vehicle not found.', status=404)
        if Vehicle.objects.filter(veh_no__iexact=veh_no).exclude(pk=vehicle.pk).exists():
            return fail(f'Another vehicle is already registered as {veh_no}.')

        updates = {'veh_no': veh_no, **_vehicle_updates(data)}
        changed = svc.apply_changes(
            vehicle, updates, vehicle=vehicle, entity='vehicle',
            entity_label=vehicle.veh_no, user=user, note=note,
        )
        vehicle.save()
        if note and not changed:
            svc.log(
                vehicle, ActivityLog.ACTION_NOTE, entity='vehicle',
                entity_label=vehicle.veh_no, note=note, user=user,
            )

    _save_documents(vehicle, data.get('documents'), user, note, creating=creating)
    _save_tyres(vehicle, data.get('tyres'), user, note)
    saved, rejected = _save_attachments(request, vehicle, user)

    vehicle = svc.vehicle_queryset().get(pk=vehicle.pk)
    payload = {'vehicle': svc.serialize_vehicle(vehicle, include_detail=True)}
    if rejected:
        payload['warning'] = 'Some files were not saved: ' + '; '.join(rejected)
    return ok(**payload)


@login_required
@require_POST
def vehicle_delete(request, pk):
    try:
        vehicle = Vehicle.objects.get(pk=pk)
    except Vehicle.DoesNotExist:
        return fail('Vehicle not found.', status=404)

    label = vehicle.veh_no
    note = svc.clean_str(body(request).get('change_note'))
    # Keep the audit trail: detach the log rows before the cascade removes them.
    ActivityLog.objects.filter(vehicle=vehicle).update(vehicle=None, vehicle_label=label)
    entry = svc.log(
        None, ActivityLog.ACTION_DELETED, entity='vehicle', entity_label=label,
        note=note or f'Vehicle {label} deleted.', user=request.user,
    )
    ActivityLog.objects.filter(pk=entry.pk).update(vehicle_label=label)
    vehicle.delete()
    return ok(deleted=label)


@login_required
@require_POST
def vehicle_renew(request, pk):
    """Quick renewal: bump one document's dates and record the history."""
    data = body(request)
    try:
        vehicle = Vehicle.objects.get(pk=pk)
    except Vehicle.DoesNotExist:
        return fail('Vehicle not found.', status=404)

    code = svc.clean_str(data.get('code'))
    try:
        doc = VehicleDocument.objects.select_related('doc_type').get(
            vehicle=vehicle, doc_type__code=code
        )
    except VehicleDocument.DoesNotExist:
        dt = DocumentType.objects.filter(code=code).first()
        if not dt:
            return fail('Unknown document type.')
        doc = VehicleDocument.objects.create(vehicle=vehicle, doc_type=dt)

    new_expiry = svc.parse_date_either(data.get('expiry_date'), data.get('expiry_date_bs'))
    if not new_expiry:
        return fail('A new expiry date is required to record a renewal.')

    previous_renewal, previous_expiry = doc.renewal_date, doc.expiry_date
    doc.renewal_date = svc.parse_date_either(
        data.get('renewal_date'), data.get('renewal_date_bs')) or timezone.localdate()
    doc.expiry_date = new_expiry
    if data.get('document_number'):
        doc.document_number = svc.clean_str(data.get('document_number'), 80)
    if data.get('issued_by'):
        doc.issued_by = svc.clean_str(data.get('issued_by'), 120)
    amount = svc.parse_decimal(data.get('amount'))
    if amount is not None:
        doc.amount = amount
    doc.save()

    svc.record_renewal(
        doc, previous_renewal=previous_renewal, previous_expiry=previous_expiry,
        note=svc.clean_str(data.get('note')) or 'Renewal recorded.',
        user=request.user, amount=amount,
    )
    vehicle = svc.vehicle_queryset().get(pk=vehicle.pk)
    return ok(vehicle=svc.serialize_vehicle(vehicle, include_detail=True))


@login_required
@require_POST
@transaction.atomic
def tyre_change(request, pk):
    """Record a tyre being changed: retire the old one, fit the new one."""
    data = body(request)
    try:
        vehicle = Vehicle.objects.get(pk=pk)
    except Vehicle.DoesNotExist:
        return fail('Vehicle not found.', status=404)

    old_tyre = None
    old_id = svc.parse_int(data.get('old_tyre_id'))
    if old_id:
        old_tyre = Tyre.objects.filter(pk=old_id, vehicle=vehicle).first()
        if not old_tyre:
            return fail('That tyre is not on this vehicle.')

    changed_date = svc.parse_date_either(
        data.get('changed_date'), data.get('changed_date_bs'))
    if not changed_date:
        return fail('Enter the date the tyre was changed, in either A.D. or B.S.')

    new_data = data.get('new_tyre') or {}
    has_new = any(svc.clean_str(new_data.get(f))
                  for f in ('serial_number', 'brand', 'size'))
    if not old_tyre and not has_new:
        return fail('Nothing to record - pick the tyre coming off, or enter the one going on.')

    reason = svc.clean_str(data.get('reason')) or 'worn'
    if reason not in dict(TyreChange.REASON_CHOICES):
        reason = 'other'
    outcome = svc.clean_str(data.get('outcome')) or TyreChange.OUTCOME_SCRAPPED
    if outcome not in dict(TyreChange.OUTCOME_CHOICES):
        outcome = TyreChange.OUTCOME_SCRAPPED

    odometer = svc.parse_int(data.get('odometer_km'))
    if (odometer is not None and old_tyre and old_tyre.fitted_km is not None
            and odometer < old_tyre.fitted_km):
        return fail(
            f'The odometer reading ({odometer} km) is lower than when this tyre was '
            f'fitted ({old_tyre.fitted_km} km). Check the reading.'
        )

    change = svc.change_tyre(
        vehicle, old_tyre,
        changed_date=changed_date,
        odometer_km=odometer,
        reason=reason,
        outcome=outcome,
        narration=svc.clean_str(data.get('narration')),
        cost=svc.parse_decimal(data.get('cost')),
        new_tyre_data=new_data if has_new else None,
        user=request.user,
    )

    # Keep the vehicle's odometer moving forward if this reading is newer.
    if odometer is not None and (vehicle.odometer_km or 0) < odometer:
        vehicle.odometer_km = odometer
        vehicle.save(update_fields=['odometer_km'])

    vehicle = svc.vehicle_queryset().get(pk=vehicle.pk)
    return ok(
        vehicle=svc.serialize_vehicle(vehicle, include_detail=True),
        change=svc.serialize_tyre_change(change),
    )


@login_required
@require_POST
def vehicle_note(request, pk):
    try:
        vehicle = Vehicle.objects.get(pk=pk)
    except Vehicle.DoesNotExist:
        return fail('Vehicle not found.', status=404)
    text = svc.clean_str(body(request).get('note'))
    if not text:
        return fail('Write something first.')
    entry = svc.log(
        vehicle, ActivityLog.ACTION_NOTE, entity='vehicle',
        entity_label=vehicle.veh_no, note=text, user=request.user,
    )
    return ok(entry=svc.serialize_log(entry))


@login_required
@require_POST
def attachment_delete(request, pk):
    try:
        att = Attachment.objects.select_related('vehicle').get(pk=pk)
    except Attachment.DoesNotExist:
        return fail('Attachment not found.', status=404)
    vehicle, name = att.vehicle, att.file.name.rsplit('/', 1)[-1]
    att.delete()          # the post_delete signal removes the file from disk
    svc.log(
        vehicle, ActivityLog.ACTION_DELETED, entity='photo', entity_label=name,
        note='Attachment removed', user=request.user,
    )
    return ok()


@login_required
@require_GET
def activity_feed(request):
    limit = min(svc.parse_int(request.GET.get('limit')) or 100, 500)
    qs = ActivityLog.objects.select_related('user')[:limit]
    return ok(entries=[svc.serialize_log(e) for e in qs])


# --------------------------------------------------------------------------
# Excel export
# --------------------------------------------------------------------------
SCOPE_LABELS = {
    'all': 'All Vehicles',
    'active': 'Fully Active',
    'expiring': 'Expiring Soon',
    'expired': 'Documents Expired',
}


@login_required
@require_GET
def export_excel(request):
    today = timezone.localdate()
    scope = (request.GET.get('scope') or 'all').lower()
    term = (request.GET.get('q') or '').strip()

    qs = svc.vehicle_queryset()
    if term:
        qs = qs.filter(
            Q(veh_no__icontains=term) | Q(model__icontains=term)
            | Q(driver_name__icontains=term) | Q(driver_phone__icontains=term)
        ).distinct()
    vehicles = list(qs)
    if scope in (Vehicle.STATUS_ACTIVE, Vehicle.STATUS_EXPIRING, Vehicle.STATUS_EXPIRED):
        vehicles = [v for v in vehicles if svc.vehicle_matches_scope(v, scope, today)]

    label = SCOPE_LABELS.get(scope, 'All Vehicles')
    if term:
        label += f' - search "{term}"'
    return workbook_response(
        vehicles, scope_label=label,
        # A full export also carries the history of vehicles that were deleted.
        include_deleted_history=(scope == 'all' and not term),
    )


# --------------------------------------------------------------------------
# User management
# --------------------------------------------------------------------------
def serialize_user(user):
    return {
        'id': user.id,
        'username': user.username,
        'full_name': user.get_full_name(),
        'email': user.email,
        'is_admin': bool(user.is_superuser or user.is_staff),
        'is_active': user.is_active,
        'last_login': timezone.localtime(user.last_login).strftime('%Y-%m-%d %H:%M')
        if user.last_login else 'Never',
    }


@login_required
@admin_required
@require_GET
def user_list(request):
    return ok(users=[serialize_user(u) for u in User.objects.order_by('username')])


@login_required
@admin_required
@require_POST
def user_save(request, pk=None):
    data = body(request)
    username = svc.clean_str(data.get('username'), 150)
    password = svc.clean_str(data.get('password'), 128)
    make_admin = bool(data.get('is_admin'))

    if not username:
        return fail('Username is required.')

    if pk:
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            return fail('User not found.', status=404)
        if User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists():
            return fail('This username already exists.')
        user.username = username
        user.email = svc.clean_str(data.get('email'), 254)
        if user.pk == request.user.pk and not make_admin:
            return fail('You cannot remove your own administrator rights.')
        user.is_staff = make_admin
        user.is_superuser = make_admin
        if password:
            user.set_password(password)
        user.save()
        if password and user.pk == request.user.pk:
            # Changing your own password invalidates your session, which would
            # log you out mid-click. Re-issue the session so you stay signed in.
            update_session_auth_hash(request, user)
        svc.log(
            None, ActivityLog.ACTION_UPDATED, entity='user', entity_label=username,
            note='User account updated' + (' (password reset)' if password else ''),
            user=request.user,
        )
    else:
        if not password:
            return fail('Password is required for a new user.')
        if User.objects.filter(username__iexact=username).exists():
            return fail('This username already exists.')
        user = User.objects.create_user(
            username=username, password=password,
            email=svc.clean_str(data.get('email'), 254),
        )
        user.is_staff = make_admin
        user.is_superuser = make_admin
        user.save()
        svc.log(
            None, ActivityLog.ACTION_CREATED, entity='user', entity_label=username,
            note='User account created', user=request.user,
        )
    return ok(user=serialize_user(user))


@login_required
@admin_required
@require_POST
def user_delete(request, pk):
    try:
        user = User.objects.get(pk=pk)
    except User.DoesNotExist:
        return fail('User not found.', status=404)
    if user.pk == request.user.pk:
        return fail('You cannot delete your own active account.')
    if user.is_superuser and User.objects.filter(is_superuser=True).count() <= 1:
        return fail('At least one administrator must remain.')
    username = user.username
    user.delete()
    svc.log(
        None, ActivityLog.ACTION_DELETED, entity='user', entity_label=username,
        note='User account deleted', user=request.user,
    )
    return ok()


# --------------------------------------------------------------------------
# SMS / notification settings
# --------------------------------------------------------------------------
def serialize_sms_settings(cfg):
    return {
        'enabled': cfg.enabled,
        'provider': cfg.provider,
        'provider_choices': [{'value': v, 'label': l} for v, l in SMSSettings.PROVIDER_CHOICES],
        'api_url': cfg.api_url,
        'has_token': bool(cfg.api_token.strip()),
        'token_masked': cfg.token_masked,
        'sender_id': cfg.sender_id,
        'http_method': cfg.http_method,
        'token_param': cfg.token_param,
        'sender_param': cfg.sender_param,
        'to_param': cfg.to_param,
        'message_param': cfg.message_param,
        'extra_params': cfg.extra_params,
        'alert_days': cfg.alert_days,
        'notify_on_expiry': cfg.notify_on_expiry,
        'repeat_reminders': cfg.repeat_reminders,
        'repeat_every_days': cfg.repeat_every_days,
        'notify_driver': cfg.notify_driver,
        'message_template': cfg.message_template,
        'daily_send_limit': cfg.daily_send_limit,
        'is_live': cfg.is_live,
        'last_run_at': timezone.localtime(cfg.last_run_at).strftime('%Y-%m-%d %H:%M')
        if cfg.last_run_at else 'Never',
        'last_run_summary': cfg.last_run_summary,
        'default_template': SMSSettings.DEFAULT_TEMPLATE,
    }


def serialize_recipient(rec):
    return {
        'id': rec.id, 'name': rec.name, 'phone': rec.phone,
        'is_active': rec.is_active, 'receive_expiring': rec.receive_expiring,
        'receive_expired': rec.receive_expired,
    }


@login_required
@admin_required
@require_GET
def sms_config(request):
    cfg = SMSSettings.load()
    return ok(
        settings=serialize_sms_settings(cfg),
        recipients=[serialize_recipient(r) for r in AlertRecipient.objects.all()],
        log=[
            {
                'phone': e.phone, 'message': e.message, 'status': e.status,
                'status_display': e.get_status_display(), 'stage': e.stage,
                'vehicle': e.vehicle.veh_no if e.vehicle else '',
                'response': e.provider_response[:300],
                'created_at': timezone.localtime(e.created_at).strftime('%Y-%m-%d %H:%M'),
            }
            for e in SMSLog.objects.select_related('vehicle')[:60]
        ],
    )


@login_required
@admin_required
@require_POST
def sms_config_save(request):
    data = body(request)
    cfg = SMSSettings.load()

    cfg.enabled = bool(data.get('enabled'))
    provider = svc.clean_str(data.get('provider')) or SMSSettings.PROVIDER_CONSOLE
    if provider in dict(SMSSettings.PROVIDER_CHOICES):
        cfg.provider = provider
    cfg.api_url = svc.clean_str(data.get('api_url'), 300)
    cfg.sender_id = svc.clean_str(data.get('sender_id'), 60)
    method = (svc.clean_str(data.get('http_method')) or 'POST').upper()
    cfg.http_method = method if method in ('GET', 'POST') else 'POST'
    cfg.token_param = svc.clean_str(data.get('token_param'), 40) or 'token'
    cfg.sender_param = svc.clean_str(data.get('sender_param'), 40) or 'from'
    cfg.to_param = svc.clean_str(data.get('to_param'), 40) or 'to'
    cfg.message_param = svc.clean_str(data.get('message_param'), 40) or 'text'
    cfg.extra_params = svc.clean_str(data.get('extra_params'))

    cfg.alert_days = max(svc.parse_int(data.get('alert_days')) or 15, 1)
    cfg.notify_on_expiry = bool(data.get('notify_on_expiry'))
    cfg.repeat_reminders = bool(data.get('repeat_reminders'))
    cfg.repeat_every_days = max(svc.parse_int(data.get('repeat_every_days')) or 3, 1)
    cfg.notify_driver = bool(data.get('notify_driver'))
    cfg.message_template = svc.clean_str(data.get('message_template')) \
        or SMSSettings.DEFAULT_TEMPLATE
    cfg.daily_send_limit = max(svc.parse_int(data.get('daily_send_limit')) or 200, 1)

    # The token is write-only: an empty field leaves the stored value alone,
    # and "__clear__" wipes it.
    token = data.get('api_token')
    if token == '__clear__':
        cfg.api_token = ''
    elif svc.clean_str(token):
        cfg.api_token = svc.clean_str(token, 255)

    cfg.save()
    svc.log(
        None, ActivityLog.ACTION_UPDATED, entity='sms', entity_label='Notification settings',
        note=f'SMS settings saved (enabled={cfg.enabled}, live={cfg.is_live})',
        user=request.user,
    )
    return ok(settings=serialize_sms_settings(cfg))


@login_required
@admin_required
@require_POST
def recipient_save(request, pk=None):
    data = body(request)
    phone = svc.clean_str(data.get('phone'), 20)
    if not phone:
        return fail('Phone number is required.')
    digits = ''.join(ch for ch in phone if ch.isdigit())
    if len(digits) < 7:
        return fail('That phone number looks too short.')

    fields = {
        'name': svc.clean_str(data.get('name'), 120),
        'phone': phone,
        'is_active': bool(data.get('is_active', True)),
        'receive_expiring': bool(data.get('receive_expiring', True)),
        'receive_expired': bool(data.get('receive_expired', True)),
    }
    if pk:
        try:
            rec = AlertRecipient.objects.get(pk=pk)
        except AlertRecipient.DoesNotExist:
            return fail('Recipient not found.', status=404)
        if AlertRecipient.objects.filter(phone=phone).exclude(pk=rec.pk).exists():
            return fail('That number is already on the list.')
        for field, value in fields.items():
            setattr(rec, field, value)
        rec.save()
    else:
        if AlertRecipient.objects.filter(phone=phone).exists():
            return fail('That number is already on the list.')
        rec = AlertRecipient.objects.create(**fields)
    svc.log(
        None, ActivityLog.ACTION_UPDATED, entity='sms', entity_label=rec.phone,
        note=f'Alert recipient saved ({rec.name or "unnamed"})', user=request.user,
    )
    return ok(recipient=serialize_recipient(rec))


@login_required
@admin_required
@require_POST
def recipient_delete(request, pk):
    try:
        rec = AlertRecipient.objects.get(pk=pk)
    except AlertRecipient.DoesNotExist:
        return fail('Recipient not found.', status=404)
    phone = rec.phone
    rec.delete()
    svc.log(
        None, ActivityLog.ACTION_DELETED, entity='sms', entity_label=phone,
        note='Alert recipient removed', user=request.user,
    )
    return ok()


@login_required
@admin_required
@require_POST
def sms_test(request):
    data = body(request)
    phone = svc.clean_str(data.get('phone'), 20)
    if not phone:
        return fail('Enter a number to send the test to.')
    cfg = SMSSettings.load()
    message = svc.clean_str(data.get('message')) or (
        'Test message from Bhotekoshi Group VMS. If you received this, '
        'expiry reminders are working.'
    )
    entry = send_sms(phone, message, settings_obj=cfg, stage=SMSLog.STAGE_TEST)
    return ok(
        status=entry.status,
        status_display=entry.get_status_display(),
        response=entry.provider_response,
        live=cfg.is_live,
    )


@login_required
@admin_required
@require_POST
def sms_run(request):
    dry_run = bool(body(request).get('dry_run'))
    summary = run_expiry_alerts(dry_run=dry_run, user=request.user)
    return ok(summary=summary)
