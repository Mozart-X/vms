"""
Send SMS reminders for documents that are expiring or already expired.

Run it once a day from Windows Task Scheduler (see README) or cron:

    python manage.py send_expiry_alerts

Useful flags:
    --dry-run     show what would be sent, send nothing, record nothing
    --force       ignore the "enabled" switch in Notification settings
    --date        pretend today is this date (YYYY-MM-DD), for testing
"""
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from fleet.models import SMSSettings
from fleet.sms import run_expiry_alerts


class Command(BaseCommand):
    help = 'Send SMS reminders for expiring / expired vehicle documents.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='List the messages without sending them.')
        parser.add_argument('--force', action='store_true',
                            help='Run even if automatic reminders are switched off.')
        parser.add_argument('--date', help='Treat this date as today (YYYY-MM-DD).')

    def handle(self, *args, **options):
        cfg = SMSSettings.load()
        today = timezone.localdate()
        if options.get('date'):
            try:
                today = datetime.strptime(options['date'], '%Y-%m-%d').date()
            except ValueError:
                raise CommandError('--date must look like 2026-08-07')

        if not cfg.enabled and not (options['force'] or options['dry_run']):
            self.stdout.write(self.style.WARNING(
                'Automatic reminders are switched off (Notifications > Enable). '
                'Use --force to send anyway.'
            ))
            return

        if options['force']:
            cfg.enabled = True

        if not cfg.is_live:
            self.stdout.write(self.style.WARNING(
                'No API token configured - messages will be recorded in the SMS log '
                'but not actually delivered.'
            ))

        summary = run_expiry_alerts(cfg=cfg, today=today, dry_run=options['dry_run'])

        self.stdout.write(
            f"Checked {today}: {summary['due']} reminder(s) due, "
            f"{summary['sent']} sent, {summary['simulated']} logged only, "
            f"{summary['failed']} failed, {summary['skipped']} skipped (daily cap)."
        )
        for msg in summary['messages'][:50]:
            self.stdout.write(f"  [{msg['status']}] {msg['phone']} <- {msg['text']}")
        if summary.get('note'):
            self.stdout.write(self.style.WARNING(summary['note']))
        self.stdout.write(self.style.SUCCESS('Done.'))
