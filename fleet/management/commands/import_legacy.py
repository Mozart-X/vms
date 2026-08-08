"""
Import the fleet data the old browser-only version kept in localStorage.

In the old app, open the dashboard, press F12 -> Console and run:

    copy(localStorage.getItem('vms_fleet_data'))

Paste the result into a file (e.g. old_fleet.json) and then run:

    python manage.py import_legacy old_fleet.json

Photos stored as base64 data URLs are decoded and saved as real files.
Re-running is safe: existing vehicle numbers are updated, not duplicated.
"""
import base64
import json
import uuid
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fleet.models import (
    ActivityLog,
    Attachment,
    DocumentType,
    Vehicle,
    VehicleDocument,
)
from fleet.services import parse_date

# old JSON key -> DocumentType.code
DOC_KEY_MAP = {
    'tax': 'tax',
    'insurance': 'insurance',
    'permit': 'permit',
    'jach': 'jach',
    'pollution': 'pollution',
}


class Command(BaseCommand):
    help = 'Import legacy localStorage fleet data from a JSON file.'

    def add_arguments(self, parser):
        parser.add_argument('json_file', help='Path to the exported JSON array.')
        parser.add_argument('--skip-photos', action='store_true',
                            help='Ignore base64 attachments.')

    @transaction.atomic
    def handle(self, *args, **options):
        path = Path(options['json_file'])
        if not path.exists():
            raise CommandError(f'File not found: {path}')

        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except json.JSONDecodeError as exc:
            raise CommandError(f'That file is not valid JSON: {exc}')

        if isinstance(raw, dict):                     # whole-localStorage dump
            raw = raw.get('vms_fleet_data', [])
            if isinstance(raw, str):
                raw = json.loads(raw)
        if not isinstance(raw, list):
            raise CommandError('Expected a JSON array of vehicles.')

        types = {dt.code: dt for dt in DocumentType.objects.all()}
        created = updated = photos = 0

        for row in raw:
            if not isinstance(row, dict):
                continue
            veh_no = (row.get('vehNo') or '').strip().upper()
            if not veh_no:
                continue

            vehicle, is_new = Vehicle.objects.get_or_create(veh_no=veh_no)
            vehicle.model = (row.get('model') or '')[:120]
            vehicle.chassis = (row.get('chassis') or '')[:80]
            vehicle.engine = (row.get('engine') or '')[:80]
            vehicle.driver_name = (row.get('driverName') or '')[:120]
            vehicle.driver_phone = (row.get('driverPhone') or '')[:20]
            # The old app kept tyre numbers as one free-text blob.
            legacy_tyre = (row.get('tyre') or '').strip()
            if legacy_tyre:
                note = f'Imported tyre numbers:\n{legacy_tyre}'
                vehicle.remarks = (vehicle.remarks + '\n' + note).strip() \
                    if vehicle.remarks else note
            vehicle.save()
            created += int(is_new)
            updated += int(not is_new)

            for key, code in DOC_KEY_MAP.items():
                dt = types.get(code)
                if not dt:
                    continue
                value = row.get(key)
                if value in (None, ''):
                    continue
                if isinstance(value, str):
                    renewal, expiry = None, parse_date(value)
                else:
                    renewal = parse_date(value.get('renAD'))
                    expiry = parse_date(value.get('expAD'))
                if not (renewal or expiry):
                    continue
                doc, _ = VehicleDocument.objects.get_or_create(vehicle=vehicle, doc_type=dt)
                doc.renewal_date = renewal
                doc.expiry_date = expiry
                doc.save()

            if not options['skip_photos']:
                for data_url in row.get('attachments') or []:
                    if not isinstance(data_url, str) or ',' not in data_url:
                        continue
                    header, _, payload = data_url.partition(',')
                    ext = 'jpg'
                    if 'png' in header:
                        ext = 'png'
                    elif 'webp' in header:
                        ext = 'webp'
                    try:
                        binary = base64.b64decode(payload)
                    except Exception:
                        continue
                    Attachment.objects.create(
                        vehicle=vehicle,
                        file=ContentFile(binary, name=f'{uuid.uuid4().hex[:10]}.{ext}'),
                        caption='Imported from the old system',
                    )
                    photos += 1

            ActivityLog.objects.create(
                vehicle=vehicle, vehicle_label=vehicle.veh_no,
                action=ActivityLog.ACTION_CREATED, entity='vehicle',
                entity_label=vehicle.veh_no,
                note='Imported from the legacy browser storage.',
            )

        self.stdout.write(self.style.SUCCESS(
            f'Imported {created} new vehicle(s), updated {updated}, '
            f'saved {photos} photo(s).'
        ))
