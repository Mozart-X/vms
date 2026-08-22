"""
Regression tests for the SMS reminder cadence.

Reminders must nag at most once every ``repeat_every_days`` within a stage.
A bug once anchored the repeat "bucket" to the global calendar instead of to
the document's own alert window, so a document that entered its stage
mid-cycle could be messaged on two consecutive days. These tests pin the
corrected behaviour.
"""
import datetime

from django.test import TestCase
from django.utils import timezone

from fleet import sms as smsmod
from fleet.models import (
    AlertRecipient, DocumentType, SMSSettings, Vehicle, VehicleDocument,
)


class ReminderCadenceTests(TestCase):
    def setUp(self):
        self.cfg = SMSSettings.load()
        self.cfg.enabled = True
        self.cfg.notify_on_expiry = True
        self.cfg.repeat_reminders = True
        self.cfg.repeat_every_days = 3
        self.cfg.alert_days = 15
        self.cfg.save()
        AlertRecipient.objects.create(name='Boss', phone='9811111111')
        self.vehicle = Vehicle.objects.create(veh_no='ba 1')
        self.tax = DocumentType.objects.get(code='tax')

    def _run_daily(self, expiry, first_offset, last_offset):
        """Run the daily cron across a date span; return the days it fired."""
        doc = VehicleDocument.objects.create(
            vehicle=self.vehicle, doc_type=self.tax, expiry_date=expiry)
        fired = []
        for offset in range(first_offset, last_offset + 1):
            day = expiry + datetime.timedelta(days=offset)
            summary = smsmod.run_expiry_alerts(self.cfg, day, dry_run=False)
            if summary['sent'] + summary['simulated']:
                fired.append(day)
        return doc, fired

    def test_within_stage_gap_is_never_below_cadence(self):
        # Expiry deliberately off any tidy 3-day calendar boundary.
        expiry = datetime.date(2026, 9, 4)
        _, fired = self._run_daily(expiry, -15, 20)

        # Split reminders into the two stages and check spacing within each.
        warn = [d for d in fired if d <= expiry]
        expired = [d for d in fired if d > expiry]
        for stage_days in (warn, expired):
            gaps = [(stage_days[i + 1] - stage_days[i]).days
                    for i in range(len(stage_days) - 1)]
            self.assertTrue(
                all(g >= self.cfg.repeat_every_days for g in gaps),
                f'reminders sent closer than the cadence: {gaps} in '
                f'{[d.isoformat() for d in stage_days]}',
            )
        self.assertTrue(warn, 'expected at least one warning-stage reminder')
        self.assertTrue(expired, 'expected at least one expired-stage reminder')

    def test_first_repeat_is_a_full_cadence_after_the_first_notice(self):
        expiry = datetime.date(2026, 9, 4)
        _, fired = self._run_daily(expiry, -15, 6)
        warn = [d for d in fired if d <= expiry]
        self.assertGreaterEqual(len(warn), 2)
        self.assertEqual((warn[1] - warn[0]).days, self.cfg.repeat_every_days)

    def test_running_twice_the_same_day_sends_once(self):
        expiry = timezone.localdate() + datetime.timedelta(days=5)
        VehicleDocument.objects.create(
            vehicle=self.vehicle, doc_type=self.tax, expiry_date=expiry)
        first = smsmod.run_expiry_alerts(self.cfg, dry_run=False)
        second = smsmod.run_expiry_alerts(self.cfg, dry_run=False)
        self.assertEqual(first['due'], 1)
        self.assertEqual(second['due'], 0)

    def test_repeat_off_notifies_once_per_stage(self):
        self.cfg.repeat_reminders = False
        self.cfg.save()
        expiry = datetime.date(2026, 9, 4)
        _, fired = self._run_daily(expiry, -15, 20)
        warn = [d for d in fired if d <= expiry]
        expired = [d for d in fired if d > expiry]
        self.assertEqual(len(warn), 1, 'warn stage should notify exactly once')
        self.assertEqual(len(expired), 1, 'expired stage should notify exactly once')


import shutil
import tempfile

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import override_settings

from fleet.models import Attachment

_TMP_MEDIA = tempfile.mkdtemp(prefix='vms-test-media-')


@override_settings(MEDIA_ROOT=_TMP_MEDIA)
class AttachmentFileCleanupTests(TestCase):
    """Deleting an attachment (by any route) must not orphan its file on disk."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_TMP_MEDIA, ignore_errors=True)
        super().tearDownClass()

    def _attach(self, vehicle, name, data=b'DATA'):
        # Return the stored file name, captured now: FieldFile.delete() nulls
        # instance.file.name, so it must be read before the row is deleted.
        att = Attachment(vehicle=vehicle)
        att.file.save(name, ContentFile(data), save=True)
        return att.file.name

    def _on_disk(self, name):
        return default_storage.exists(name)

    def test_direct_delete_removes_file(self):
        v = Vehicle.objects.create(veh_no='ac 1')
        name = self._attach(v, 'photo.jpg')
        self.assertTrue(self._on_disk(name))
        Attachment.objects.get(vehicle=v).delete()
        self.assertFalse(self._on_disk(name))

    def test_vehicle_cascade_removes_files(self):
        v = Vehicle.objects.create(veh_no='ac 2')
        n1 = self._attach(v, 'a.jpg')
        n2 = self._attach(v, 'b.pdf', b'%PDF')
        v.delete()
        self.assertFalse(self._on_disk(n1))
        self.assertFalse(self._on_disk(n2))

    def test_bulk_queryset_delete_removes_file(self):
        v = Vehicle.objects.create(veh_no='ac 3')
        name = self._attach(v, 'bulk.jpg')
        Attachment.objects.filter(vehicle=v).delete()
        self.assertFalse(self._on_disk(name))


class NepaliMessagePlaceholderTests(TestCase):
    """The Nepali SMS placeholders must distinguish expired from expiring and
    render Devanagari, so a single Nepali template reads correctly for both."""

    def setUp(self):
        self.v = Vehicle.objects.create(veh_no='ba 9', model='Tata')
        self.tax = DocumentType.objects.get(code='tax')
        self.today = datetime.date(2026, 8, 22)

    def _msg(self, expiry, template):
        from fleet import services as svc
        doc = VehicleDocument(vehicle=self.v, doc_type=self.tax, expiry_date=expiry)
        state, days = svc.doc_status(expiry, 15, self.today)
        return svc.build_message(template, self.v, doc, state, days)

    def test_expired_vs_expiring_differ(self):
        tmpl = '{state_np}|{days_np}|{expiry_npd}'
        expired = self._msg(self.today - datetime.timedelta(days=29), tmpl)
        expiring = self._msg(self.today + datetime.timedelta(days=4), tmpl)
        self.assertIn('सकिसकेको', expired)      # "has expired"
        self.assertIn('अगावै', expired)          # "... days ago"
        self.assertIn('सकिँदै', expiring)        # "expiring"
        self.assertIn('बाँकी', expiring)         # "... left"
        self.assertNotEqual(expired, expiring)

    def test_devanagari_digits_used(self):
        msg = self._msg(self.today + datetime.timedelta(days=4), '{days_left_np}|{days_np}')
        self.assertIn('४', msg)                  # 4 in Devanagari
        self.assertNotIn('4', msg)               # no ASCII digit leaks
