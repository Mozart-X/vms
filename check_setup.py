"""
Post-move health check for the Bhotekoshi Group VMS.

Run this after copying/extracting the project onto another machine. It verifies
that every file arrived, that the Python packages are installed, that the
database is reachable and seeded, and that the dashboard actually renders -
then prints a plain ALL OK / problems-found summary.

None of your fleet data is touched - no vehicle, document, tyre, history or
settings record is created, changed or deleted, and no SMS is sent. (It does
briefly open and then remove a temporary login session in order to prove the
dashboard renders.)

Usage:  double-click check-setup.bat   (or:  python check_setup.py)
"""
import importlib
import os
import sys
import traceback
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)
sys.path.insert(0, str(BASE_DIR))

WIDTH = 74
results = []          # (level, label, detail)  level: ok | warn | action | fail


def record(level, label, detail=''):
    results.append((level, label, detail))
    tag = {'ok': '[  OK  ]', 'warn': '[ WARN ]',
           'action': '[ TODO ]', 'fail': '[ FAIL ]'}[level]
    print(f'{tag} {label}')
    if not detail:
        return
    # Passing checks report their findings as plain indented notes; anything
    # that needs attention gets an arrow so it stands out.
    prefix = '         ' if level == 'ok' else '         -> '
    for chunk in str(detail).splitlines():
        print(f'{prefix}{chunk}')


def check(label, fn, *, fatal=False, warn_only=False):
    """Run fn(); it returns True, or a string detail, or raises."""
    try:
        outcome = fn()
    except Exception as exc:
        record('warn' if warn_only else 'fail', label, f'{type(exc).__name__}: {exc}')
        if fatal:
            summarise(early=True)
            sys.exit(1)
        return False
    if outcome is True or outcome is None:
        record('ok', label)
        return True
    if isinstance(outcome, tuple):
        level, detail = outcome
        record(level, label, detail)
        return level == 'ok'
    record('warn' if warn_only else 'fail', label, outcome)
    if fatal:
        summarise(early=True)
        sys.exit(1)
    return False


def heading(text):
    print()
    print(text)
    print('-' * WIDTH)


# ==========================================================================
print('=' * WIDTH)
print('  BHOTEKOSHI GROUP - VMS INSTALLATION CHECK'.center(WIDTH))
print('=' * WIDTH)
print(f'Project folder: {BASE_DIR}')

# --------------------------------------------------------------------------
heading('1. Python and required packages')

def py_version():
    major, minor = sys.version_info[:2]
    if (major, minor) < (3, 10):
        return f'Python {major}.{minor} found; this project needs Python 3.10 or newer.'
    return ('ok', '')

check(f'Python {sys.version_info.major}.{sys.version_info.minor}.'
      f'{sys.version_info.micro}', py_version, fatal=True)


def package(name, hint):
    def inner():
        try:
            module = importlib.import_module(name)
        except ImportError:
            return f'Not installed. Fix it with:  pip install -r requirements.txt\n({hint})'
        version = (module.get_version() if name == 'django'
                   else getattr(module, '__version__', '?'))
        return ('ok', f'version {version}')
    return inner


for mod, label, hint in [
    ('django', 'Django', 'the web framework the whole system runs on'),
    ('openpyxl', 'openpyxl', 'needed for Export to Excel'),
    ('requests', 'requests', 'needed to send SMS through your provider'),
]:
    check(f'{label} installed', package(mod, hint), fatal=(mod == 'django'))

# --------------------------------------------------------------------------
heading('2. Project files')

REQUIRED_FILES = [
    'manage.py', 'requirements.txt', 'README.md',
    'vms/__init__.py', 'vms/settings.py', 'vms/urls.py', 'vms/wsgi.py',
    'fleet/__init__.py', 'fleet/models.py', 'fleet/services.py', 'fleet/api.py',
    'fleet/views.py', 'fleet/urls.py', 'fleet/admin.py', 'fleet/apps.py',
    'fleet/sms.py', 'fleet/exports.py',
    'fleet/nepali_date.py', 'fleet/bs_calendar_data.py',
    'fleet/migrations/__init__.py',
    'fleet/migrations/0001_initial.py',
    'fleet/migrations/0002_seed_defaults.py',
    'fleet/management/commands/send_expiry_alerts.py',
    'fleet/management/commands/import_legacy.py',
    'fleet/templates/fleet/index.html',
    'fleet/templates/fleet/login.html',
    'fleet/static/fleet/style.css',
    'fleet/static/fleet/app.js',
    'fleet/static/fleet/img/bbg-logo.jpg',
]


def files_present():
    missing = [f for f in REQUIRED_FILES if not (BASE_DIR / f).exists()]
    if missing:
        return ('The zip is incomplete - these are missing:\n  '
                + '\n  '.join(missing))
    return ('ok', '')


check(f'All {len(REQUIRED_FILES)} code/template/static files present', files_present,
      fatal=True)


def empty_files():
    empties = [f for f in REQUIRED_FILES
               if (BASE_DIR / f).stat().st_size == 0 and not f.endswith('__init__.py')]
    if empties:
        return 'These files arrived empty (corrupted transfer):\n  ' + '\n  '.join(empties)
    return ('ok', '')


check('No files arrived empty / truncated', empty_files)


def frontend_design_intact():
    """The look is a deliverable - confirm its markers survived the move."""
    html = (BASE_DIR / 'fleet/templates/fleet/index.html').read_text(encoding='utf-8')
    css = (BASE_DIR / 'fleet/static/fleet/style.css').read_text(encoding='utf-8')
    markers = {
        'premium-title heading': 'premium-title' in html,
        'VMS sidebar wordmark': 'sidebar-vms-title' in html,
        'shine animation': '@keyframes shine' in html,
        'gold accent colour': '#c5a059' in html or '#c5a059' in css,
        'navy brand colour': '#0d1b2a' in html,
        'four dashboard cards': html.count('dashboard-card') >= 4,
        'action buttons': '.btn-view' in css and '.btn-delete' in css,
    }
    lost = [name for name, present in markers.items() if not present]
    if lost:
        return 'Design pieces missing: ' + ', '.join(lost)
    return ('ok', '')


check('Dashboard design intact (colours, fonts, cards)', frontend_design_intact)


def media_writable():
    media = BASE_DIR / 'media'
    media.mkdir(exist_ok=True)
    probe = media / '.write_test'
    try:
        probe.write_text('ok', encoding='utf-8')
        probe.unlink()
    except Exception as exc:
        return f'Cannot write into {media} - photo uploads will fail. ({exc})'
    return ('ok', '')


check('media/ folder exists and is writable (photo uploads)', media_writable)


def launchers():
    missing = [n for n in ('start-vms.bat', 'send-alerts.bat') if not (BASE_DIR / n).exists()]
    if missing:
        return ('warn', 'Missing: ' + ', '.join(missing)
                + '  (only needed on Windows; you can still use "python manage.py runserver")')
    return ('ok', '')


check('Launcher scripts present', launchers, warn_only=True)

# --------------------------------------------------------------------------
heading('3. Django configuration')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'vms.settings')


def django_boots():
    import django
    django.setup()
    return True


check('Settings load and app registry builds', django_boots, fatal=True)

import django  # noqa: E402
from django.conf import settings as dj_settings  # noqa: E402
from django.utils import timezone  # noqa: E402


def system_checks():
    from io import StringIO

    from django.core.management import call_command
    buf = StringIO()
    call_command('check', stdout=buf, stderr=buf)
    output = buf.getvalue().strip()
    if 'no issues' not in output.lower() and output:
        return output
    return ('ok', '')


check('Django system checks pass', system_checks)


def urls_resolve():
    from django.urls import reverse
    names = ['fleet:dashboard', 'fleet:login', 'fleet:logout', 'fleet:vehicle_list',
             'fleet:vehicle_create', 'fleet:export_excel', 'fleet:sms_config',
             'fleet:sms_run', 'fleet:user_list', 'fleet:bootstrap']
    broken = []
    for name in names:
        try:
            reverse(name)
        except Exception as exc:
            broken.append(f'{name}: {exc}')
    if broken:
        return '\n'.join(broken)
    return ('ok', '')


check('All page and API addresses resolve', urls_resolve)


def timezone_ok():
    return ('ok', '') if dj_settings.TIME_ZONE else 'No timezone configured.'


check(f'Timezone = {dj_settings.TIME_ZONE}', timezone_ok)

# --------------------------------------------------------------------------
heading('4. Database')


def db_connects():
    from django.db import connection
    connection.ensure_connection()
    return True


check('Database file opens', db_connects, fatal=True)


def migrations_applied():
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    executor = MigrationExecutor(connection)
    pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    if pending:
        return ('action',
                f'The database is not built yet ({len(pending)} migration(s) waiting).\n'
                'Run this once, here in this folder:\n'
                '    python manage.py migrate\n'
                'then run this check again. (start-vms.bat also does it for you.)')
    return ('ok', '')


migrations_ready = check('All database migrations applied', migrations_applied,
                         warn_only=True)

if migrations_ready:
    from fleet.models import (ActivityLog, AlertRecipient, DocumentType, SMSSettings,
                              Tyre, Vehicle, VehicleDocument)
    from django.contrib.auth import get_user_model

    def doc_types():
        expected = {'tax', 'insurance', 'permit', 'jach', 'pollution'}
        found = set(DocumentType.objects.values_list('code', flat=True))
        missing = expected - found
        if missing:
            return f'Document types missing from the database: {", ".join(sorted(missing))}'
        extra = found - expected
        return ('ok', f'{len(found)} document types tracked'
                + (f'; you added: {", ".join(sorted(extra))}' if extra else ''))

    check('Document types seeded (Tax, Insurance, Permit, Jach, Pollution)', doc_types)

    def admin_exists():
        User = get_user_model()
        admins = list(User.objects.filter(is_superuser=True)
                      .values_list('username', flat=True))
        if not admins:
            return ('No administrator account found. Create one with:  '
                    'python manage.py createsuperuser')
        return ('ok', f'administrator(s): {", ".join(admins)}')

    check('At least one administrator account exists', admin_exists)

    def settings_row():
        cfg = SMSSettings.load()
        state = ('live - messages will be delivered' if cfg.is_live
                 else ('reminders ON but log-only (no API token yet)' if cfg.enabled
                       else 'reminders OFF'))
        return ('ok', f'SMS: {state}; warning window {cfg.alert_days} days')

    check('Notification settings readable', settings_row)

    def data_summary():
        v = Vehicle.objects.count()
        d = VehicleDocument.objects.count()
        t = Tyre.objects.count()
        logs = ActivityLog.objects.count()
        rec = AlertRecipient.objects.count()
        tally = (f'vehicles: {v} | documents: {d} | tyres: {t} | '
                 f'history entries: {logs} | alert numbers: {rec}')
        if v == 0:
            return ('warn',
                    tally + '\nThe database has no vehicles. That is normal on a fresh '
                    'install.\nIf you expected your data to be here, copy db.sqlite3 and '
                    'the media\nfolder across from the old machine - see README section 7.')
        return ('ok', tally)

    check('Your data', data_summary, warn_only=True)

    def media_matches_db():
        from fleet.models import Attachment
        missing = [a.file.name for a in Attachment.objects.all()
                   if not (Path(dj_settings.MEDIA_ROOT) / a.file.name).exists()]
        if missing:
            return ('warn',
                    f'{len(missing)} attachment file(s) are recorded in the database but '
                    'the actual files are missing - copy the whole media/ folder across.\n'
                    + '\n'.join(missing[:5]))
        return ('ok', '')

    check('Uploaded photos match the database records', media_matches_db, warn_only=True)

# --------------------------------------------------------------------------
heading('5. Does it actually work?')

if migrations_ready:
    def login_page_renders():
        from django.test import Client
        response = Client().get('/login/')
        if response.status_code != 200:
            return f'Login page returned HTTP {response.status_code}'
        body = response.content.decode()
        if 'Fleet Management System' not in body:
            return 'Login page rendered but its content looks wrong.'
        if 'bbg-logo' not in body:
            return ('warn', 'Login page renders but the BBG logo image is not linked.')
        return ('ok', '')

    check('Login page renders', login_page_renders)

    def dashboard_renders():
        from django.contrib.sessions.models import Session
        from django.test import Client
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.filter(is_superuser=True).first()
        if not admin:
            return ('warn', 'Skipped - no administrator account to render it with.')
        client = Client()
        client.force_login(admin)
        session_key = client.cookies['sessionid'].value
        try:
            response = client.get('/')
            if response.status_code != 200:
                return f'Dashboard returned HTTP {response.status_code}'
            body = response.content.decode()
            needed = ['premium-title', 'sidebar-vms-title', 'dashboard-card',
                      'Fleet Inventory', 'Jach Pass', 'app.js', 'style.css',
                      'nepaliCalendarData', 'B.S. dates']
            absent = [n for n in needed if n not in body]
            if absent:
                return 'Dashboard rendered but these parts are missing: ' + ', '.join(absent)
        finally:
            # don't leave a login session behind
            Session.objects.filter(session_key=session_key).delete()
        return ('ok', '')

    check('Dashboard renders with all its parts', dashboard_renders)

    def anonymous_is_blocked():
        from django.test import Client
        response = Client().get('/api/vehicles/')
        if response.status_code not in (302, 403):
            return (f'Unauthenticated request to the API returned HTTP '
                    f'{response.status_code} instead of being blocked.')
        return ('ok', '')

    check('Not-logged-in visitors are blocked from the data', anonymous_is_blocked)

    def excel_builds():
        from fleet.exports import build_workbook
        from fleet.services import vehicle_queryset
        wb = build_workbook(list(vehicle_queryset()), scope_label='Installation check')
        expected = ['Fleet Summary', 'Documents', 'Expiry Report', 'Tyres',
                    'Tyre Changes', 'Change History', 'Renewals']
        missing = [s for s in expected if s not in wb.sheetnames]
        if missing:
            return 'Excel workbook is missing sheets: ' + ', '.join(missing)
        return ('ok', f'sheets: {", ".join(wb.sheetnames)}')

    check('Excel export builds (all 7 sheets)', excel_builds)

    def reminder_engine():
        """Dry run only - works out what is due, sends and saves nothing."""
        from fleet.sms import run_expiry_alerts
        summary = run_expiry_alerts(dry_run=True)
        return ('ok', f'{summary["due"]} reminder(s) would be due today')

    check('Expiry reminder engine runs (dry run, nothing sent)', reminder_engine)

    def nepali_dates():
        """Convert dates whose BS and AD forms are both publicly documented."""
        import datetime

        from fleet import nepali_date as bs
        anchors = [
            ((2000, 1, 1), datetime.date(1943, 4, 14), 'BS 2000 New Year'),
            ((2072, 1, 12), datetime.date(2015, 4, 25), 'Gorkha earthquake'),
            ((2072, 6, 3), datetime.date(2015, 9, 20), 'Constitution Day'),
            ((2081, 4, 1), datetime.date(2024, 7, 16), 'Fiscal year 2081/82'),
            ((2081, 10, 1), datetime.date(2025, 1, 14), 'Maghe Sankranti'),
            ((2083, 1, 1), datetime.date(2026, 4, 14), 'BS 2083 New Year'),
        ]
        wrong = []
        for parts, ad, label in anchors:
            if bs.to_ad(*parts) != ad:
                wrong.append(f'{label}: got {bs.to_ad(*parts)}, expected {ad}')
            back = bs.from_ad(ad)
            if not back or back.tuple != parts:
                wrong.append(f'{label}: {ad} converted back to {back}')
        if wrong:
            return 'Nepali date conversion is wrong:\n' + '\n'.join(wrong)

        today_bs = bs.today()
        if not today_bs or today_bs.to_ad() != timezone.localdate():
            return "Today's Nepali date does not round-trip."
        return ('ok', f'today is {today_bs.format("long")} B.S.; '
                      f'range BS {bs.MIN_BS_YEAR}-{bs.MAX_BS_YEAR} '
                      f'(AD {bs.MIN_AD_DATE.year}-{bs.MAX_AD_DATE.year})')

    check('Nepali (Bikram Sambat) dates convert correctly', nepali_dates)

    def nepali_table_sound():
        """A BS year is always 365 or 366 days; a month always 29-32."""
        from fleet import nepali_date as bs
        bad_years = [y for y in range(bs.MIN_BS_YEAR, bs.MAX_BS_YEAR + 1)
                     if bs.days_in_year(y) not in (365, 366)]
        bad_months = [(y, m) for y in range(bs.MIN_BS_YEAR, bs.MAX_BS_YEAR + 1)
                      for m in range(1, 13)
                      if not 29 <= bs.days_in_month(y, m) <= 32]
        if bad_years or bad_months:
            return (f'Calendar table is corrupted - bad years {bad_years[:4]}, '
                    f'bad months {bad_months[:4]}')
        years = bs.MAX_BS_YEAR - bs.MIN_BS_YEAR + 1
        return ('ok', f'{years} Bikram Sambat years tabulated, '
                      f'cross-verified {bs.VERIFIED_MIN_BS_YEAR}-{bs.VERIFIED_MAX_BS_YEAR}')

    check('Nepali calendar table is intact', nepali_table_sound)

    def alert_command_exists():
        from django.core.management import get_commands
        commands = get_commands()
        for name in ('send_expiry_alerts', 'import_legacy'):
            if name not in commands:
                return f'Management command "{name}" is not registered.'
        return ('ok', '')

    check('Scheduled-job commands are registered', alert_command_exists)
else:
    record('warn', 'Functional tests skipped',
           'Run "python manage.py migrate" first, then run this check again.')


# ==========================================================================
def summarise(early=False):
    failed = [r for r in results if r[0] == 'fail']
    todo = [r for r in results if r[0] == 'action']
    warned = [r for r in results if r[0] == 'warn']
    passed = [r for r in results if r[0] == 'ok']

    def listing(rows):
        for _, label, detail in rows:
            print(f'      - {label}')
            for line in str(detail).splitlines():
                print(f'          {line}')

    print()
    print('=' * WIDTH)
    print(f'  {len(passed)} passed   {len(warned)} warning(s)   '
          f'{len(todo)} to do   {len(failed)} failed')
    print('=' * WIDTH)
    print()

    if failed:
        print('  PROBLEMS FOUND - the system is not ready yet:')
        listing(failed)
        print()
        print('  Most problems are fixed by running these two commands here:')
        print('      pip install -r requirements.txt')
        print('      python manage.py migrate')
        return 1

    if todo:
        print('  ALMOST THERE - the files all arrived, but one step is left:')
        listing(todo)
        return 2

    if warned:
        print('  ALL OK - everything moved across successfully.')
        print()
        print('  Worth a look (not errors):')
        listing(warned)
    else:
        print('  ALL OK - everything moved across successfully and is ready to use.')

    print()
    print('  Start the system with:  start-vms.bat')
    print('  Then open:              http://127.0.0.1:8000')
    print('  Login:                  admin / admin12345   (change it in Manage Users)')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(summarise())
    except SystemExit:
        raise
    except Exception:
        print()
        print('The check itself crashed - this is the detail:')
        traceback.print_exc()
        sys.exit(1)
