"""Page views: the login screen and the dashboard shell."""
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from pathlib import Path

from django.conf import settings as dj_settings

from . import nepali_date as bs
from . import services as svc
from .models import SMSSettings


def asset_version():
    """Newest timestamp among the CSS/JS files, used to bust browser caches.

    Without this a browser happily keeps serving the previous app.js after an
    update, and the new features silently do not appear.
    """
    base = Path(__file__).resolve().parent / 'static' / 'fleet'
    stamps = []
    for name in ('app.js', 'style.css'):
        try:
            stamps.append(int((base / name).stat().st_mtime))
        except OSError:
            pass
    return max(stamps) if stamps else 1


@never_cache
def login_view(request):
    if request.user.is_authenticated:
        return redirect('fleet:dashboard')

    error = ''
    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''
        user = authenticate(request, username=username, password=password)
        if user is None:
            # Usernames were case-insensitive in the old localStorage version;
            # keep that behaviour so existing logins still work.
            from django.contrib.auth import get_user_model
            match = get_user_model().objects.filter(username__iexact=username).first()
            if match:
                user = authenticate(request, username=match.username, password=password)
        if user is not None and user.is_active:
            login(request, user)
            return redirect(request.GET.get('next') or 'fleet:dashboard')
        error = 'Invalid Username or Password'

    return render(request, 'fleet/login.html', {'error': error})


def logout_view(request):
    logout(request)
    return redirect('fleet:login')


@never_cache
@login_required
def dashboard(request):
    today = timezone.localdate()
    vehicles = list(svc.vehicle_queryset())
    cfg = SMSSettings.load()
    doc_types = svc.active_document_types()

    return render(request, 'fleet/index.html', {
        'counts': svc.dashboard_counts(vehicles, today),
        'doc_types': doc_types,
        'table_doc_types': [dt for dt in doc_types if dt.show_in_table],
        'is_admin': request.user.is_superuser or request.user.is_staff,
        'alert_days': cfg.alert_days,
        'sms_ready': cfg.is_live,
        'sms_enabled': cfg.enabled,
        'today': today,
        'today_bs': svc.bs_iso(today),
        'today_bs_long': bs.describe(today, 'long'),
        'today_bs_full': bs.describe(today, 'full'),
        # Embedded rather than fetched, so BS conversion in the form works even
        # if the bootstrap request is slow or fails.
        'nepali_payload': bs.browser_payload(),
        'asset_version': asset_version(),
        'export_url': reverse('fleet:export_excel'),
    })
