"""
Excel export.

Produces one workbook with five sheets:
  Fleet Summary | Documents | Expiry Report | Tyres | Change History

Respects the filter + search currently applied on the dashboard, so
"Export Excel" while looking at *Expired* gives you just those vehicles.
"""
from datetime import date as date_cls
from io import BytesIO

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import ActivityLog, DocumentRenewal, Tyre, TyreChange, Vehicle
from .services import (
    STATUS_EXPIRED,
    STATUS_EXPIRING,
    active_document_types,
    bs_iso,
    bs_long,
    days_phrase,
    doc_status,
    vehicle_status,
)

NAVY = '0D1B2A'
GOLD = 'C5A059'
HEADER_FILL = PatternFill('solid', fgColor=NAVY)
HEADER_FONT = Font(color='FFFFFF', bold=True, size=11)
TITLE_FONT = Font(color=NAVY, bold=True, size=14)
RED_FONT = Font(color='B02A37', bold=True)
AMBER_FONT = Font(color='B45309', bold=True)
GREEN_FONT = Font(color='0F7B4F')
THIN = Side(style='thin', color='D5D9DE')
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _write_header(ws, headers, title=None):
    row = 1
    if title:
        ws.cell(row=1, column=1, value=title).font = TITLE_FONT
        today_bs = bs_long(timezone.localdate())
        stamp = f'Generated {timezone.localtime():%Y-%m-%d %H:%M}'
        if today_bs:
            stamp += f'   ({today_bs} B.S.)'
        ws.cell(row=2, column=1, value=stamp).font = \
            Font(size=9, italic=True, color='6C757D')
        row = 4
    for col, head in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=col, value=head)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = BORDER
    ws.freeze_panes = ws.cell(row=row + 1, column=1)
    return row + 1


def _autosize(ws, min_width=9, max_width=42):
    widths = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            length = max(len(line) for line in str(cell.value).split('\n'))
            widths[cell.column] = max(widths.get(cell.column, 0), length)
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = \
            max(min_width, min(width + 2, max_width))


def _status_font(status):
    if status == STATUS_EXPIRED:
        return RED_FONT
    if status == STATUS_EXPIRING:
        return AMBER_FONT
    return GREEN_FONT


STATUS_LABELS = {
    'active': 'Active',
    'expiring': 'Expiring Soon',
    'expired': 'Expired',
    'unset': 'No date',
}


def build_workbook(vehicles, *, scope_label='All Vehicles', today=None,
                   include_deleted_history=False):
    today = today or timezone.localdate()
    doc_types = active_document_types()
    wb = Workbook()

    # ---------------- Sheet 1: Fleet Summary ----------------
    ws = wb.active
    ws.title = 'Fleet Summary'
    headers = ['Vehicle No.', 'Model', 'Chassis No.', 'Engine No.', 'Driver', 'Driver Phone',
               'Owner', 'Odometer (km)', 'Tyres Fitted', 'Overall Status']
    headers += [dt.short_name or dt.name for dt in doc_types]
    headers += ['Photos', 'Remarks', 'Last Updated']
    row = _write_header(ws, headers, title=f'Bhotekoshi Group - Fleet Inventory ({scope_label})')

    for v in vehicles:
        docs = v.documents_by_code()
        status = vehicle_status(v, today)
        values = [
            v.veh_no, v.model, v.chassis, v.engine, v.driver_name, v.driver_phone,
            v.owner_name, v.odometer_km, v.active_tyre_count, STATUS_LABELS.get(status, status),
        ]
        for dt in doc_types:
            doc = docs.get(dt.code)
            values.append(doc.expiry_date if doc and doc.expiry_date else '')
        values += [len(v.attachments.all()), v.remarks,
                   timezone.localtime(v.updated_at).strftime('%Y-%m-%d %H:%M')]

        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.border = BORDER
            if isinstance(value, date_cls):
                cell.number_format = 'YYYY-MM-DD'
        ws.cell(row=row, column=10).font = _status_font(status)

        # colour each document expiry cell by its own state
        for idx, dt in enumerate(doc_types):
            doc = docs.get(dt.code)
            if not doc or not doc.expiry_date:
                continue
            state, _ = doc_status(doc.expiry_date, doc.alert_days, today)
            ws.cell(row=row, column=11 + idx).font = _status_font(state)
        row += 1

    _autosize(ws)

    # ---------------- Sheet 2: Documents ----------------
    ws = wb.create_sheet('Documents')
    headers = ['Vehicle No.', 'Document', 'Document No.', 'Issued By',
               'Renewal Date', 'Renewal (B.S.)', 'Expiry Date', 'Expiry (B.S.)',
               'Expiry (Nepali)', 'Days Left', 'Status', 'Amount',
               'Renewals Recorded', 'Notes']
    row = _write_header(ws, headers, title='Document Register')
    for v in vehicles:
        for doc in sorted(v.documents.all(), key=lambda d: d.doc_type.order):
            state, days = doc_status(doc.expiry_date, doc.alert_days, today)
            values = [
                v.veh_no, doc.doc_type.name, doc.document_number, doc.issued_by,
                doc.renewal_date, bs_iso(doc.renewal_date),
                doc.expiry_date, bs_iso(doc.expiry_date), bs_long(doc.expiry_date),
                days, STATUS_LABELS.get(state, state), doc.amount,
                doc.renewals.count(), doc.notes,
            ]
            for col, value in enumerate(values, start=1):
                cell = ws.cell(row=row, column=col, value=value)
                cell.border = BORDER
                if col in (5, 7) and value:
                    cell.number_format = 'YYYY-MM-DD'
            ws.cell(row=row, column=11).font = _status_font(state)
            row += 1
    _autosize(ws)

    # ---------------- Sheet 3: Expiry Report ----------------
    ws = wb.create_sheet('Expiry Report')
    headers = ['Urgency', 'Vehicle No.', 'Driver', 'Driver Phone', 'Document',
               'Expiry Date', 'Expiry (B.S.)', 'Days Left', 'Note']
    row = _write_header(ws, headers, title='Expiring & Expired Documents')
    flagged = []
    for v in vehicles:
        for doc in v.documents.all():
            state, days = doc_status(doc.expiry_date, doc.alert_days, today)
            if state in (STATUS_EXPIRED, STATUS_EXPIRING):
                flagged.append((days, v, doc, state))
    flagged.sort(key=lambda item: item[0])
    for days, v, doc, state in flagged:
        values = [STATUS_LABELS.get(state, state), v.veh_no, v.driver_name, v.driver_phone,
                  doc.doc_type.name, doc.expiry_date, bs_iso(doc.expiry_date),
                  days, days_phrase(days)]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.border = BORDER
            if col == 6 and value:
                cell.number_format = 'YYYY-MM-DD'
        ws.cell(row=row, column=1).font = _status_font(state)
        row += 1
    if not flagged:
        ws.cell(row=row, column=1, value='No documents expiring or expired. All clear.').font = \
            GREEN_FONT
    _autosize(ws)

    # ---------------- Sheet 4: Tyres ----------------
    ws = wb.create_sheet('Tyres')
    headers = ['Vehicle No.', 'Position', 'Serial No.', 'Brand', 'Size',
               'Fitted Date', 'Fitted (B.S.)', 'Fitted km',
               'Removed Date', 'Removed (B.S.)', 'Removed km', 'Run km',
               'Status', 'Price', 'Notes']
    row = _write_header(ws, headers, title='Tyre Register')
    for v in vehicles:
        for tyre in v.tyres.all():
            values = [v.veh_no, tyre.position, tyre.serial_number, tyre.brand, tyre.size,
                      tyre.fitted_date, bs_iso(tyre.fitted_date), tyre.fitted_km,
                      tyre.removed_date, bs_iso(tyre.removed_date), tyre.removed_km,
                      tyre.run_km, tyre.get_status_display(), tyre.price, tyre.notes]
            for col, value in enumerate(values, start=1):
                cell = ws.cell(row=row, column=col, value=value)
                cell.border = BORDER
                if col in (6, 9) and value:
                    cell.number_format = 'YYYY-MM-DD'
            row += 1
    _autosize(ws)

    # ---------------- Sheet 5: Tyre Changes ----------------
    ws = wb.create_sheet('Tyre Changes')
    headers = ['Date Changed', 'Date (B.S.)', 'Vehicle No.', 'Position',
               'Tyre Removed', 'Tyre Fitted', 'Ran (km)', 'Odometer (km)',
               'Reason', 'Old Tyre', 'Cost', 'Narration', 'Recorded By']
    row = _write_header(ws, headers, title='Tyre Change Log')
    changes = (
        TyreChange.objects.filter(vehicle__in=vehicles)
        .select_related('vehicle', 'recorded_by')[:5000]
    )
    for change in changes:
        values = [
            change.changed_date, bs_iso(change.changed_date), change.vehicle.veh_no,
            change.position, change.old_label, change.new_label,
            change.run_km, change.odometer_km, change.get_reason_display(),
            change.get_old_tyre_outcome_display(), change.cost, change.narration,
            change.recorded_by.username if change.recorded_by else 'system',
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.border = BORDER
            if col == 1 and value:
                cell.number_format = 'YYYY-MM-DD'
        row += 1
    if not changes:
        ws.cell(row=row, column=1, value='No tyre changes recorded yet.')
    _autosize(ws)

    # ---------------- Sheet 6: Change History ----------------
    ws = wb.create_sheet('Change History')
    headers = ['Date / Time', 'Vehicle No.', 'Action', 'Item', 'Field',
               'Previous Value', 'New Value', 'Note', 'User']
    row = _write_header(ws, headers, title='Change & Renewal History')
    veh_ids = [v.id for v in vehicles]
    log_filter = Q(vehicle_id__in=veh_ids)
    if include_deleted_history:
        # Vehicles that were deleted keep their trail with vehicle=None.
        log_filter |= Q(vehicle__isnull=True)
    logs = ActivityLog.objects.filter(log_filter).select_related('user')[:5000]
    for entry in logs:
        values = [
            timezone.localtime(entry.created_at).strftime('%Y-%m-%d %H:%M'),
            entry.vehicle_label, entry.get_action_display(), entry.entity_label,
            entry.field, entry.old_value, entry.new_value, entry.note,
            entry.user.username if entry.user else 'system',
        ]
        for col, value in enumerate(values, start=1):
            ws.cell(row=row, column=col, value=value).border = BORDER
        row += 1
    _autosize(ws)

    # ---------------- Sheet 7: Renewals ----------------
    ws = wb.create_sheet('Renewals')
    headers = ['Recorded At', 'Vehicle No.', 'Document', 'Previous Renewal',
               'Previous Expiry', 'Previous Expiry (B.S.)', 'New Renewal',
               'New Expiry', 'New Expiry (B.S.)', 'Amount', 'Note', 'Recorded By']
    row = _write_header(ws, headers, title='Renewal Log')
    renewals = (
        DocumentRenewal.objects.filter(document__vehicle_id__in=veh_ids)
        .select_related('document__vehicle', 'document__doc_type', 'recorded_by')[:5000]
    )
    for r in renewals:
        values = [
            timezone.localtime(r.recorded_at).strftime('%Y-%m-%d %H:%M'),
            r.document.vehicle.veh_no, r.document.doc_type.name,
            r.previous_renewal_date, r.previous_expiry_date,
            bs_iso(r.previous_expiry_date),
            r.renewal_date, r.expiry_date, bs_iso(r.expiry_date),
            r.amount, r.note,
            r.recorded_by.username if r.recorded_by else 'system',
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.border = BORDER
            if col in (4, 5, 7, 8) and value:
                cell.number_format = 'YYYY-MM-DD'
        row += 1
    _autosize(ws)

    return wb


def workbook_response(vehicles, scope_label='All Vehicles', filename=None,
                      include_deleted_history=False):
    wb = build_workbook(vehicles, scope_label=scope_label,
                        include_deleted_history=include_deleted_history)
    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    filename = filename or f'BBG_Fleet_{timezone.localtime():%Y%m%d_%H%M}.xlsx'
    response = HttpResponse(
        stream.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
