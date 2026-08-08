"""
Django settings for the Bhotekoshi Group Vehicle Management System (VMS).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=''):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


# --- Security -------------------------------------------------------------
# For production set VMS_SECRET_KEY and VMS_DEBUG=0 in the environment.
SECRET_KEY = env('VMS_SECRET_KEY', 'dev-only-insecure-key-change-me-in-production')
DEBUG = env_bool('VMS_DEBUG', True)

ALLOWED_HOSTS = [h.strip() for h in env('VMS_ALLOWED_HOSTS', '*').split(',') if h.strip()]
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in env('VMS_CSRF_TRUSTED_ORIGINS', '').split(',') if o.strip()
]

# --- Applications ---------------------------------------------------------
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'fleet',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'vms.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'vms.wsgi.application'
ASGI_APPLICATION = 'vms.asgi.application'

# --- Database -------------------------------------------------------------
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# --- Localisation ---------------------------------------------------------
LANGUAGE_CODE = 'en-us'
TIME_ZONE = env('VMS_TIME_ZONE', 'Asia/Kathmandu')
USE_I18N = True
USE_TZ = True

# --- Static & media -------------------------------------------------------
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static'] if (BASE_DIR / 'static').exists() else []

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Uploaded photos are compressed client-side, but keep a hard server-side cap.
MAX_UPLOAD_SIZE_MB = int(env('VMS_MAX_UPLOAD_SIZE_MB', '10'))
DATA_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024

# --- Auth flow ------------------------------------------------------------
LOGIN_URL = 'fleet:login'
LOGIN_REDIRECT_URL = 'fleet:dashboard'
LOGOUT_REDIRECT_URL = 'fleet:login'
SESSION_COOKIE_AGE = 60 * 60 * 12          # 12 hours
SESSION_SAVE_EVERY_REQUEST = True

# --- Fleet defaults -------------------------------------------------------
# The dashboard "Expiring Soon" bucket and the SMS reminder window.
VMS_ALERT_DAYS = int(env('VMS_ALERT_DAYS', '15'))

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {'format': '[{asctime}] {levelname} {name}: {message}', 'style': '{'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'simple'},
        'file': {
            'class': 'logging.FileHandler',
            'filename': BASE_DIR / 'vms.log',
            'formatter': 'simple',
            'encoding': 'utf-8',
        },
    },
    'root': {'handlers': ['console'], 'level': 'INFO'},
    'loggers': {
        'fleet': {'handlers': ['console', 'file'], 'level': 'INFO', 'propagate': False},
    },
}
