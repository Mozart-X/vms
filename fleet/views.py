"""Page views: the login screen and the dashboard shell."""
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import services as svc
from .models import SMSSettings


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
        'export_url': reverse('fleet:export_excel'),
    })
