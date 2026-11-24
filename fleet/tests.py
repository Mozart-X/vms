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

    def test_warning_gap_is_never_below_cadence(self):
        # Expiry deliberately off any tidy 3-day calendar boundary.
        expiry = datetime.date(2026, 9, 4)
        _, fired = self._run_daily(expiry, -15, 20)

        warn = [d for d in fired if d <= expiry]
        gaps = [(warn[i + 1] - warn[i]).days for i in range(len(warn) - 1)]
        self.assertTrue(
            all(g >= self.cfg.repeat_every_days for g in gaps),
            f'warnings sent closer than the cadence: {gaps}',
        )
        self.assertTrue(warn, 'expected at least one warning-stage reminder')

    def test_expired_notifies_exactly_once(self):
        # Even with repeat reminders ON, an expired document gets ONE notice,
        # the day after it lapses, then silence.
        expiry = datetime.date(2026, 9, 4)
        _, fired = self._run_daily(expiry, -1, 40)
        expired = [d for d in fired if d > expiry]
        self.assertEqual(len(expired), 1, f'expected one expired notice, got {expired}')
        self.assertEqual(expired[0], expiry + datetime.timedelta(days=1),
                         'the expired notice should land the day after expiry')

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


class DormantVehicleTests(TestCase):
    """is_active=False must actually retire a vehicle: hidden from the fleet
    views and counts, and skipped by SMS reminders, but still reachable."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.tax = DocumentType.objects.get(code='tax')
        self.today = datetime.date(2026, 9, 2)
        self.active = Vehicle.objects.create(veh_no='active 1', is_active=True)
        VehicleDocument.objects.create(
            vehicle=self.active, doc_type=self.tax,
            expiry_date=self.today - datetime.timedelta(days=5))
        self.dormant = Vehicle.objects.create(veh_no='flood 1', is_active=False)
        VehicleDocument.objects.create(
            vehicle=self.dormant, doc_type=self.tax,
            expiry_date=self.today - datetime.timedelta(days=5))
        User = get_user_model()
        User.objects.create_superuser('admin', password='pw-12345!')
        self.client.login(username='admin', password='pw-12345!')

    def _list(self, scope):
        d = self.client.get(f'/api/vehicles/?scope={scope}').json()
        return d, {v['veh_no'] for v in d['vehicles']}

    def test_dormant_hidden_from_normal_scopes(self):
        for scope in ('all', 'active', 'expiring', 'expired'):
            _, names = self._list(scope)
            self.assertNotIn('FLOOD 1', names, f'dormant leaked into scope={scope}')

    def test_dormant_scope_shows_only_dormant(self):
        _, names = self._list('retired')
        self.assertEqual(names, {'FLOOD 1'})

    def test_counts_exclude_dormant(self):
        d, _ = self._list('all')
        self.assertEqual(d['counts']['retired'], 1)
        self.assertEqual(d['counts']['total'], 1)      # only the active one
        self.assertEqual(d['counts']['expired'], 1)    # the active one's tax

    def test_sms_skips_dormant(self):
        cfg = SMSSettings.load()
        cfg.enabled = True
        cfg.notify_on_expiry = True
        cfg.save()
        AlertRecipient.objects.create(name='Boss', phone='9800000000')
        pending = smsmod.collect_due_alerts(cfg, self.today)
        vehnos = {p['vehicle'].veh_no for p in pending}
        self.assertIn('ACTIVE 1', vehnos)
        self.assertNotIn('FLOOD 1', vehnos)

    def test_detail_still_reachable(self):
        r = self.client.get(f'/api/vehicles/{self.dormant.pk}/')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()['vehicle']['is_active'])

    def test_can_toggle_via_save(self):
        import json
        r = self.client.post(
            f'/api/vehicles/{self.active.pk}/save/',
            data=json.dumps({'veh_no': 'ACTIVE 1', 'is_active': False}),
            content_type='application/json')
        self.assertTrue(r.json()['ok'])
        self.active.refresh_from_db()
        self.assertFalse(self.active.is_active)


class SmsFailureDetectionTests(TestCase):
    """The gateway returns HTTP 200 even on failure (error in the JSON body).
    Those must be recorded as FAILED, not Sent."""

    class _Resp:
        def __init__(self, status, body):
            self.status_code, self.text = status, body
        def json(self):
            import json as _j
            return _j.loads(self.text)

    def test_provider_ok_matrix(self):
        ok = smsmod._provider_ok
        self.assertTrue(ok(self._Resp(200, '{"error":false}')))
        self.assertFalse(ok(self._Resp(200, '{"error":true,"message":"bad token"}')))
        self.assertTrue(ok(self._Resp(200, 'plain OK')))
        self.assertFalse(ok(self._Resp(502, 'Bad Gateway')))
        self.assertFalse(ok(self._Resp(200, '{"success":false}')))

    def test_send_sms_records_failed_on_body_error(self):
        from unittest import mock
        cfg = SMSSettings.load()
        cfg.enabled = True
        cfg.provider = SMSSettings.PROVIDER_SPARROW
        cfg.api_url = 'http://example.test/sms'
        cfg.api_token = 'TESTTOKEN'
        cfg.save()
        self.assertTrue(cfg.is_live)
        resp = self._Resp(200, '{"error":true,"message":"The provided Auth Token is not valid."}')
        with mock.patch.object(smsmod.requests, 'post', return_value=resp):
            entry = smsmod.send_sms('9779800000000', 'hi', settings_obj=cfg)
        self.assertEqual(entry.status, smsmod.SMSLog.STATUS_FAILED)

    def test_send_sms_records_sent_on_body_success(self):
        from unittest import mock
        cfg = SMSSettings.load()
        cfg.enabled = True
        cfg.provider = SMSSettings.PROVIDER_SPARROW
        cfg.api_url = 'http://example.test/sms'
        cfg.api_token = 'TESTTOKEN'
        cfg.save()
        resp = self._Resp(200, '{"error":false,"message":"1 messages has been queued for delivery."}')
        with mock.patch.object(smsmod.requests, 'post', return_value=resp):
            entry = smsmod.send_sms('9779800000000', 'hi', settings_obj=cfg)
        self.assertEqual(entry.status, smsmod.SMSLog.STATUS_SENT)


class DashboardRenderTests(TestCase):
    """The dashboard template still renders, with the new SMS-failure banner."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        get_user_model().objects.create_superuser('u', password='pw-123456!')
        self.client.login(username='u', password='pw-123456!')

    def test_dashboard_renders_with_banner_and_retired_nav(self):
        r = self.client.get('/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('smsFailBanner', html)      # failure banner element
        self.assertIn('modalIsActive', html)       # retire toggle
        self.assertIn("filterTable('retired'", html)
        self.assertIn('vehicleCards', html)      # card grid container
        self.assertIn('fleetSearch', html)       # search bar above the list

    def test_bootstrap_reports_sms_failures(self):
        from fleet.models import SMSLog
        SMSLog.objects.create(phone='9779800000000', message='x',
                              status=SMSLog.STATUS_FAILED,
                              provider_response='{"error":true}')
        r = self.client.get('/api/bootstrap/')
        self.assertEqual(r.json()['sms']['failures_recent'], 1)
