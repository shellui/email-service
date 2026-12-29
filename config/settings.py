"""
Django settings for Shellui email-service.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import tomllib
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured
from shellui_django.admin_sso import admin_sso_from_env

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / '.env')


def _env_csv(name, default):
    raw = os.getenv(name, '').strip()
    if not raw:
        return list(default)
    return [item.strip() for item in raw.split(',') if item.strip()]


def _env_float(name, default):
    raw = os.getenv(name, '').strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f'{name} must be a number. Got: {raw!r}') from exc


def _env_int(name, default):
    raw = os.getenv(name, '').strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f'{name} must be an integer. Got: {raw!r}') from exc


def _env_bool(name, default: bool) -> bool:
    raw = os.getenv(name, '').strip()
    if not raw:
        return default
    return raw.lower() in {'1', 'true', 'yes', 'on'}


def _caches_config(redis_url: str) -> dict:
    """Shared cache for rate limits. LocMem when REDIS_URL is unset (local dev)."""
    if redis_url:
        return {
            'default': {
                'BACKEND': 'django.core.cache.backends.redis.RedisCache',
                'LOCATION': redis_url,
            }
        }
    return {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'email-service',
        }
    }


def _celery_broker_url(redis_url: str, override: str) -> str:
    """Broker for the scheduled jobs: ``CELERY_BROKER_URL`` when set, else ``REDIS_URL``."""
    return (override or '').strip() or (redis_url or '').strip()


def _service_scope(service_name: str, default: str = 'email-service') -> str:
    """Normalize ``OTEL_SERVICE_NAME`` into a Celery queue and Redis lock prefix."""
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '-', (service_name or '').strip()).strip('-')
    return cleaned or default


def scheduled_jobs_beat_schedule() -> dict:
    """
    Celery beat entries for the scheduled jobs.

    ``expires`` drops a message that waited longer than its period (worker down or
    busy), so a backlog never turns into a burst of runs.
    """
    from celery.schedules import crontab

    return {
        'purge-deleted-companies': {
            'task': 'actions.purge_deleted_companies',
            'schedule': timedelta(seconds=60),
            'options': {'expires': 55},
        },
        'retry-webhooks': {
            'task': 'actions.retry_webhooks',
            'schedule': timedelta(seconds=60),
            'options': {'expires': 55},
        },
        'sweep-email-queue': {
            'task': 'email.sweep_email_queue',
            'schedule': timedelta(seconds=60),
            'options': {'expires': 55},
        },
        'purge-expired-data': {
            'task': 'actions.purge_expired_data',
            # Hourly at minute 17: off the top of the hour, where many jobs start.
            'schedule': crontab(minute=17),
            'options': {'expires': 3000},
        },
    }


def _fernet_key_from_secret(secret: str) -> str:
    digest = hashlib.sha256(secret.encode('utf-8')).digest()
    return base64.urlsafe_b64encode(digest).decode('ascii')


_secret_key = os.getenv('SECRET_KEY', '').strip()
if not _secret_key:
    raise ImproperlyConfigured(
        '\n'
        'SECRET_KEY is not set. email-service cannot start.\n'
        '\n'
        'How to fix:\n'
        '  1. Copy the example env file:\n'
        '       cp .env.example .env\n'
        '  2. Set SECRET_KEY in .env.\n'
        '  3. Generate a strong key:\n'
        '       python -c "from django.core.management.utils import '
        'get_random_secret_key; print(get_random_secret_key())"\n'
    )
SECRET_KEY = _secret_key

DEBUG = os.getenv('DEBUG', 'false').strip().lower() in {'1', 'true', 'yes', 'on'}
# Frozen at import. The test runner later sets DEBUG=False, and that must not
# reject a local short key. manage.py check reads this flag, not DEBUG.
SECRET_KEY_ENFORCE_STRENGTH = not DEBUG
SETUP_TOKEN = os.getenv('SETUP_TOKEN', '').strip()
LOG_LEVEL = os.getenv('LOG_LEVEL', 'DEBUG' if DEBUG else 'INFO').strip().upper() or (
    'DEBUG' if DEBUG else 'INFO'
)

ALLOWED_HOSTS = _env_csv('ALLOWED_HOSTS', ('localhost', '127.0.0.1'))
CSRF_TRUSTED_ORIGINS = _env_csv(
    'CSRF_TRUSTED_ORIGINS',
    (
        'http://localhost:8004',
        'http://127.0.0.1:8004',
        'http://localhost:4000',
        'http://127.0.0.1:4000',
        'http://localhost:5174',
        'http://127.0.0.1:5174',
        'http://localhost:5175',
        'http://127.0.0.1:5175',
        'https://admin.shellui.com',
    ),
)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')


def _project_version():
    pyproject = BASE_DIR / 'pyproject.toml'
    with pyproject.open('rb') as fh:
        data = tomllib.load(fh)
    version = str(data.get('project', {}).get('version', '')).strip()
    if not version:
        raise ImproperlyConfigured(f'project.version is missing in {pyproject}')
    return version


VERSION = _project_version()

INSTALLED_APPS = [
    # Before django.contrib.admin: its admin/login.html adds Connect with Shellui.
    'shellui_django.admin_sso',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    # WhiteNoise serves static files in development too, with the CORS header web fonts need.
    'whitenoise.runserver_nostatic',
    'django.contrib.staticfiles',
    'shellui_django.ui',
    'corsheaders',
    'rest_framework',
    'drf_spectacular',
    'drf_spectacular_sidecar',
    'config.apps.ConfigConfig',
    'apps.authapi',
    'apps.email',
    'apps.actions',
]

# Django admin sign-in with a Shellui identity staff account. Off until ADMIN_SSO_CLIENT_ID is set.
SHELLUI_ADMIN_SSO = admin_sso_from_env(
    {
        'ADMIN_SSO_CLIENT_ID': os.getenv('ADMIN_SSO_CLIENT_ID', ''),
        'ADMIN_SSO_CLIENT_SECRET': os.getenv('ADMIN_SSO_CLIENT_SECRET', ''),
        'ADMIN_SSO_ISSUER': os.getenv('ADMIN_SSO_ISSUER', ''),
        'ADMIN_SSO_JWKS': os.getenv('ADMIN_SSO_JWKS', ''),
        'ADMIN_SSO_REDIRECT_URI': os.getenv('ADMIN_SSO_REDIRECT_URI', ''),
    },
    debug=DEBUG,
)

REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'apps.authapi.mcp_schema.McpAutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'apps.authapi.service_auth.ShelluiAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'apps.authapi.permissions.IsAuthenticatedPrincipal',
    ],
    'EXCEPTION_HANDLER': 'config.exceptions.exception_handler',
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
}

SPECTACULAR_SETTINGS = {
    'TITLE': 'Shellui Email API',
    'DESCRIPTION': (
        'Email templates, company provider settings, and delivery for Shellui. '
        'Service callers send `Authorization: Bearer esk_<token>`. '
        'Admin callers send a Bearer JWT issued by identity-service.'
    ),
    'VERSION': VERSION,
    'SERVE_INCLUDE_SCHEMA': False,
    # ReDoc and Swagger UI ship from the sidecar package, pinned with the app, and are served
    # from our own static files. The CDN's redoc@latest moved to 3.x (an ES module) and broke
    # the page, so nothing on the docs pages loads from an unpinned CDN anymore.
    'REDOC_DIST': 'SIDECAR',
    'SWAGGER_UI_DIST': 'SIDECAR',
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR',
    'SWAGGER_UI_SETTINGS': {
        'persistAuthorization': False,
    },
    'TAGS': [
        {'name': 'send', 'description': 'Direct send and event ingest.'},
        {'name': 'messages', 'description': 'Message status and cancellation.'},
        {'name': 'catalog', 'description': 'Service events, suggested subjects, and default designs.'},
        {'name': 'library', 'description': 'Built-in and company email designs.'},
        {'name': 'templates', 'description': 'Event copies and their versions.'},
        {'name': 'broadcasts', 'description': 'One-shot audience campaigns.'},
        {'name': 'rules', 'description': 'Per-company email rules.'},
        {'name': 'provider', 'description': 'Company sending provider credentials.'},
        {'name': 'auth-link-hosts', 'description': 'Allowed hosts for magic link URLs in templates.'},
        {'name': 'stats', 'description': 'Per-company delivery statistics.'},
        {'name': 'suppressions', 'description': 'Address suppressions.'},
        {'name': 'lanes', 'description': 'Priority lane pause switches.'},
        {'name': 'privacy', 'description': 'Erasure of stored addresses.'},
        {'name': 'actions', 'description': 'Outbound Shellui Actions webhooks.'},
        {'name': 'service-clients', 'description': 'Service API keys issued to other Shellui services.'},
        {'name': 'newsletters', 'description': 'Newsletter lists, subscribers, and the public sign-up endpoint.'},
        {'name': 'health', 'description': 'Service health checks.'},
        {'name': 'mcp-tools', 'description': 'Operations exposed to Shellui MCP agents.'},
    ],
    'POSTPROCESSING_HOOKS': ['apps.authapi.spectacular_hooks.postprocess_mcp_tool_tags'],
    # Keep choice help_text as the parameter description. Do not append "* `value` - value".
    'ENUM_GENERATE_CHOICE_DESCRIPTION': False,
    'ENUM_NAME_OVERRIDES': {
        'AudienceModeEnum': ['filter', 'pick', 'newsletter'],
        'SubscriberAddModeEnum': ['confirm', 'consented'],
        'ScheduledJobRunStatusEnum': ['running', 'succeeded', 'failed'],
    },
    'PREPROCESSING_HOOKS': ['apps.authapi.spectacular_hooks.preprocessing_exclude_internal_endpoints'],
}

MIDDLEWARE = [
    # Outermost: every response, including /health/live and redirects, carries X-Request-ID.
    'config.request_context.RequestIdMiddleware',
    # First: /health/live answers before host checks and the https redirect.
    'config.health.LivenessMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'config.span_attributes.ShelluiSpanMiddleware',
]

ROOT_URLCONF = 'config.urls'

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

WSGI_APPLICATION = 'config.wsgi.application'

# Branded page for browsers, JSON under the API prefixes (config/errors.py).
CSRF_FAILURE_VIEW = 'config.errors.csrf_failure'

REDIS_URL = os.getenv('REDIS_URL', '').strip()
CACHES = _caches_config(REDIS_URL)

# See docs/scheduled-jobs.md. The broker is REDIS_URL unless CELERY_BROKER_URL is set.
# SCHEDULER_ENABLED and EMAIL_WORKERS_ENABLED are read by the entrypoint; they are here
# so tests and checks see them.
SCHEDULER_ENABLED = _env_bool('SCHEDULER_ENABLED', True)
EMAIL_WORKERS_ENABLED = _env_bool('EMAIL_WORKERS_ENABLED', True)
CELERY_BROKER_URL = _celery_broker_url(REDIS_URL, os.getenv('CELERY_BROKER_URL', ''))
_service_scope_name = _service_scope(os.getenv('OTEL_SERVICE_NAME', ''))
CELERY_TASK_DEFAULT_QUEUE = _service_scope_name
SCHEDULER_LOCK_PREFIX = f'{_service_scope_name}:scheduler'
CELERY_TIMEZONE = 'UTC'
CELERY_ENABLE_UTC = True
CELERY_TASK_IGNORE_RESULT = True
CELERY_RESULT_EXPIRES = None
CELERY_RESULT_BACKEND = None
CELERY_TASK_SERIALIZER = 'json'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
CELERY_WORKER_REDIRECT_STDOUTS = False
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BEAT_SCHEDULE = scheduled_jobs_beat_schedule()
# In-memory scheduler. PersistentScheduler writes a shelve/dbm file, and on
# Python 3.13 and later the default dbm is sqlite, which can crash Beat with
# "locking protocol". Last-run times are not kept; the schedule is CELERY_BEAT_SCHEDULE.
CELERY_BEAT_SCHEDULER = 'celery.beat.Scheduler'

POSTGRES_DATABASE_URL = os.getenv('POSTGRES_DATABASE_URL', '').strip()
POSTGRES_SSL_REQUIRE = _env_bool('POSTGRES_SSL_REQUIRE', not DEBUG)

if POSTGRES_DATABASE_URL:
    DATABASES = {
        'default': dj_database_url.parse(
            POSTGRES_DATABASE_URL,
            conn_max_age=600,
            ssl_require=POSTGRES_SSL_REQUIRE,
        )
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': os.getenv('SQLITE_PATH', str(BASE_DIR / 'db.sqlite3')),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']

if DEBUG:
    WHITENOISE_USE_FINDERS = True
    WHITENOISE_AUTOREFRESH = True
WHITENOISE_MIMETYPES = {'.ttf': 'font/ttf'}

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
    },
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# ---------------------------------------------------------------------------
# Identity / JWKS authentication
#
# Prefer a local JWKS document in production (no runtime HTTP to identity):
#   IDENTITY_JWKS_FILE=/app/data/jwks.json
#   IDENTITY_JWKS={"keys":[...]}
# Or fetch at runtime (cached, short HTTP timeout):
#   IDENTITY_JWKS_URL=https://id.shellui.com/.well-known/jwks.json
#   IDENTITY_SERVICE_URL=https://id.shellui.com
# Local/dev can still fall back to:
#   http://localhost:8001/.well-known/jwks.json
# ---------------------------------------------------------------------------


def _identity_jwks_env_configured() -> bool:
    for name in (
        'IDENTITY_JWKS_FILE',
        'IDENTITY_JWKS',
        'IDENTITY_JWKS_URL',
        'IDENTITY_SERVICE_URL',
    ):
        if os.getenv(name, '').strip():
            return True
    return False


def _parse_jwks_document(raw: str, *, source: str) -> dict:
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ImproperlyConfigured(f'{source} is not valid JSON: {exc}') from exc
    if not isinstance(document, dict) or not isinstance(document.get('keys'), list):
        raise ImproperlyConfigured(f'{source} must be a JWKS object with a "keys" array.')
    if not document['keys']:
        raise ImproperlyConfigured(f'{source} has an empty "keys" array.')
    return document


def _load_static_jwks() -> tuple[dict | None, str | None, str | None]:
    file_path = os.getenv('IDENTITY_JWKS_FILE', '').strip()
    if file_path:
        path = Path(file_path)
        if not path.is_absolute():
            path = BASE_DIR / path
        if not path.is_file():
            raise ImproperlyConfigured(f'IDENTITY_JWKS_FILE not found: {path}')
        return _parse_jwks_document(path.read_text(encoding='utf-8'), source=str(path)), 'file', str(path)

    raw = os.getenv('IDENTITY_JWKS', '').strip()
    if raw:
        return _parse_jwks_document(raw, source='IDENTITY_JWKS'), 'env', None
    return None, None, None


def _resolve_identity_jwks_url(*, allow_localhost_fallback: bool) -> str | None:
    explicit = os.getenv('IDENTITY_JWKS_URL', '').strip()
    if explicit:
        return explicit.rstrip('/')
    base = os.getenv('IDENTITY_SERVICE_URL', '').strip().rstrip('/')
    if base:
        return f'{base}/.well-known/jwks.json'
    if allow_localhost_fallback:
        return 'http://localhost:8001/.well-known/jwks.json'
    return None


IDENTITY_JWKS_DOCUMENT, IDENTITY_JWKS_SOURCE, IDENTITY_JWKS_FILE = _load_static_jwks()
IDENTITY_SERVICE_URL = os.getenv('IDENTITY_SERVICE_URL', '').strip().rstrip('/') or (
    'http://localhost:8001' if DEBUG else None
)
if IDENTITY_JWKS_DOCUMENT is not None:
    IDENTITY_JWKS_URL = os.getenv('IDENTITY_JWKS_URL', '').strip().rstrip('/') or None
else:
    IDENTITY_JWKS_URL = _resolve_identity_jwks_url(allow_localhost_fallback=DEBUG)
    if IDENTITY_JWKS_URL is not None and not IDENTITY_JWKS_URL.startswith(('http://', 'https://')):
        raise ImproperlyConfigured(
            f'IDENTITY_JWKS_URL must be an absolute http(s) URL. Got: {IDENTITY_JWKS_URL!r}\n'
            'Prefer a local document in production:\n'
            '  IDENTITY_JWKS_FILE=/app/data/jwks.json\n'
            '  IDENTITY_JWKS={"keys":[...]}\n'
            'Or a fetch URL:\n'
            '  IDENTITY_JWKS_URL=https://id.shellui.com/.well-known/jwks.json\n'
            '  IDENTITY_SERVICE_URL=https://id.shellui.com'
        )
IDENTITY_ISSUER = os.getenv('IDENTITY_ISSUER', '').strip() or None
IDENTITY_AUDIENCE = os.getenv('IDENTITY_AUDIENCE', '').strip() or None
JWKS_CACHE_TTL = _env_int('JWKS_CACHE_TTL', 900)
JWKS_TIMEOUT = _env_float('JWKS_TIMEOUT', 15)
JWKS_RETRIES = _env_int('JWKS_RETRIES', 2)
JWT_HS256_FALLBACK_SECRET = os.getenv('JWT_HS256_FALLBACK_SECRET', '').strip() or None
ALLOW_JWT_HS256_FALLBACK = os.getenv('ALLOW_JWT_HS256_FALLBACK', '').strip().lower() in {
    '1',
    'true',
    'yes',
    'on',
}
if JWT_HS256_FALLBACK_SECRET and not DEBUG and not ALLOW_JWT_HS256_FALLBACK:
    raise ImproperlyConfigured(
        'JWT_HS256_FALLBACK_SECRET is set but DEBUG is false. '
        'HS256 fallback must not be enabled in production. '
        'Unset JWT_HS256_FALLBACK_SECRET, or set DEBUG=true for local use, '
        'or set ALLOW_JWT_HS256_FALLBACK=true only if you fully understand the risk.'
    )
JWT_ALGORITHMS = _env_csv('JWT_ALGORITHMS', ('RS256',))

_jwt_private_pem = os.getenv('JWT_PRIVATE_KEY', '').strip().replace('\\n', '\n')
JWT_KEY_ID = os.getenv('JWT_KEY_ID', '').strip()
JWT_ACTIVE_KEY_ID = JWT_KEY_ID
JWT_ISSUER = IDENTITY_ISSUER or ''
JWT_AUDIENCE = IDENTITY_AUDIENCE or ''

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=1),
    'ISSUER': JWT_ISSUER,
    'AUDIENCE': JWT_AUDIENCE,
}
if _jwt_private_pem:
    SIMPLE_JWT['ALGORITHM'] = 'RS256'
    SIMPLE_JWT['SIGNING_KEY'] = _jwt_private_pem

MCP_RATE_LIMITS = {
    'mcp_agent': {'limit': 120, 'window': 60},
}

# Allow-all is a local convenience. Production (DEBUG=false) stays off unless set explicitly.
CORS_ALLOW_ALL_ORIGINS = _env_bool('CORS_ALLOW_ALL_ORIGINS', DEBUG)
CORS_ALLOWED_ORIGINS = [
    'http://localhost:4000',
    'http://127.0.0.1:4000',
    'http://localhost:5174',
    'http://127.0.0.1:5174',
    'http://localhost:5175',
    'http://127.0.0.1:5175',
    'https://admin.shellui.com',
]
for _origin in os.getenv('CORS_ALLOWED_ORIGINS', '').split(','):
    _origin = _origin.strip()
    if _origin and _origin not in CORS_ALLOWED_ORIGINS:
        CORS_ALLOWED_ORIGINS.append(_origin)

CORS_ALLOW_CREDENTIALS = _env_bool('CORS_ALLOW_CREDENTIALS', False)
if CORS_ALLOW_ALL_ORIGINS and CORS_ALLOW_CREDENTIALS:
    raise ImproperlyConfigured(
        'CORS_ALLOW_ALL_ORIGINS=true with CORS_ALLOW_CREDENTIALS=true is unsafe. '
        'Use explicit CORS_ALLOWED_ORIGINS when credentials are enabled.'
    )
CORS_ALLOW_PRIVATE_NETWORK = _env_bool('CORS_ALLOW_PRIVATE_NETWORK', True)
CORS_ALLOW_HEADERS = list(
    {
        'accept',
        'accept-encoding',
        'authorization',
        'content-type',
        'dnt',
        'origin',
        'user-agent',
        'x-csrftoken',
        'x-requested-with',
        'cache-control',
        'x-request-id',
    }
)
CORS_EXPOSE_HEADERS = ['X-Request-ID']

SECURE_SSL_REDIRECT = _env_bool('SECURE_SSL_REDIRECT', not DEBUG)
X_FRAME_OPTIONS = 'DENY'
SECURE_HSTS_SECONDS = _env_int('SECURE_HSTS_SECONDS', 31536000 if not DEBUG else 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', not DEBUG)
SECURE_HSTS_PRELOAD = _env_bool('SECURE_HSTS_PRELOAD', False)
SESSION_COOKIE_SECURE = _env_bool('SESSION_COOKIE_SECURE', not DEBUG)
CSRF_COOKIE_SECURE = _env_bool('CSRF_COOKIE_SECURE', not DEBUG)
# Host-only cookies. A Domain attribute would let a sibling host plant them.
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None
SESSION_COOKIE_PATH = '/'
CSRF_COOKIE_PATH = '/'
CSRF_COOKIE_HTTPONLY = True
# __Host- cookies must be Secure. Plain HTTP keeps the historical names.
SESSION_COOKIE_NAME = '__Host-sessionid' if SESSION_COOKIE_SECURE else 'sessionid'
CSRF_COOKIE_NAME = '__Host-csrftoken' if CSRF_COOKIE_SECURE else 'csrftoken'

DJANGO_ADMIN_ENABLED = _env_bool('DJANGO_ADMIN_ENABLED', True)
GUNICORN_WORKERS = _env_int('GUNICORN_WORKERS', 2)

# Shellui Actions (outbound webhooks)
ACTIONS_WEBHOOK_TIMEOUT_SECONDS = _env_float('ACTIONS_WEBHOOK_TIMEOUT_SECONDS', 5.0)
ACTIONS_OUTBOX_MAX_ATTEMPTS = _env_int('ACTIONS_OUTBOX_MAX_ATTEMPTS', 8)
ACTIONS_WEBHOOK_ALLOW_PRIVATE = _env_bool('ACTIONS_WEBHOOK_ALLOW_PRIVATE', False)
ACTIONS_WEBHOOK_RETRY_LEASE_SECONDS = _env_int('ACTIONS_WEBHOOK_RETRY_LEASE_SECONDS', 120)
ACTIONS_WEBHOOK_SYNC_DELIVERY = _env_bool('ACTIONS_WEBHOOK_SYNC_DELIVERY', False)
EVENT_LOG_RETENTION_DAYS = _env_int('EVENT_LOG_RETENTION_DAYS', 7)

# Email
PUBLIC_BASE_URL = os.getenv('PUBLIC_BASE_URL', 'https://email.shellui.com').strip().rstrip('/')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'no-reply@shellui.com').strip()
DEFAULT_FROM_NAME = os.getenv('DEFAULT_FROM_NAME', 'Shellui').strip()
BULK_FROM_EMAIL = os.getenv('BULK_FROM_EMAIL', 'news@news.shellui.com').strip()
BULK_FROM_NAME = os.getenv('BULK_FROM_NAME', 'Shellui').strip()
EMAIL_FALLBACK_PROVIDER = os.getenv('EMAIL_FALLBACK_PROVIDER', 'none').strip().lower() or 'none'
RESEND_API_KEY = os.getenv('RESEND_API_KEY', '').strip()
# Platform SES keys, used when EMAIL_FALLBACK_PROVIDER=ses.
SES_ACCESS_KEY_ID = os.getenv('SES_ACCESS_KEY_ID', '').strip()
SES_SECRET_ACCESS_KEY = os.getenv('SES_SECRET_ACCESS_KEY', '').strip()
SES_REGION = os.getenv('SES_REGION', 'eu-central-2').strip() or 'eu-central-2'
SES_CONFIGURATION_SET = os.getenv('SES_CONFIGURATION_SET', '').strip()
# Quotas for companies on the platform fallback (no provider of their own). 0 means no limit.
EMAIL_FALLBACK_COMPANY_DAILY_LIMIT = _env_int('EMAIL_FALLBACK_COMPANY_DAILY_LIMIT', 50)
EMAIL_FALLBACK_GLOBAL_DAILY_LIMIT = _env_int('EMAIL_FALLBACK_GLOBAL_DAILY_LIMIT', 500)
EMAIL_FALLBACK_RECIPIENT_HOURLY_LIMIT = _env_int('EMAIL_FALLBACK_RECIPIENT_HOURLY_LIMIT', 5)
RESEND_WEBHOOK_SECRET = os.getenv('RESEND_WEBHOOK_SECRET', '').strip()
EMAIL_HOST = os.getenv('EMAIL_HOST', '').strip()
EMAIL_PORT = _env_int('EMAIL_PORT', 587)
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '').strip()
EMAIL_USE_TLS = _env_bool('EMAIL_USE_TLS', True)
EMAIL_USE_SSL = _env_bool('EMAIL_USE_SSL', False)
# Verify the relay certificate. Only for EMAIL_HOST: company relays are always verified.
EMAIL_SMTP_VERIFY_CERT = _env_bool('EMAIL_SMTP_VERIFY_CERT', True)
# Library images load from {EMAIL_PUBLIC_URL}/static/library/ in sent mail.
EMAIL_PUBLIC_URL = os.getenv('EMAIL_PUBLIC_URL', '').strip().rstrip('/') or PUBLIC_BASE_URL
EMAIL_NODE_BINARY = os.getenv('EMAIL_NODE_BINARY', 'node').strip() or 'node'
EMAIL_COMPOSE_TIMEOUT_SECONDS = _env_int('EMAIL_COMPOSE_TIMEOUT_SECONDS', 60)
EMAIL_MAX_DOCUMENT_BYTES = _env_int('EMAIL_MAX_DOCUMENT_BYTES', 512 * 1024)
EMAIL_DELIVER_SYNC = _env_bool('EMAIL_DELIVER_SYNC', False)
EMAIL_ALLOW_FAKE_PROVIDER = _env_bool('EMAIL_ALLOW_FAKE_PROVIDER', DEBUG)
# Company SMTP opens a connection from the worker. Off until an operator opts in.
# Even when enabled, the host must resolve to a public address.
EMAIL_ALLOW_COMPANY_SMTP = _env_bool('EMAIL_ALLOW_COMPANY_SMTP', False)
_LOCAL_AUTH_HOSTS = {'localhost', '127.0.0.1', '::1'}
_auth_host_default = ('id.shellui.com', 'localhost', '127.0.0.1') if DEBUG else ('id.shellui.com',)
EMAIL_AUTH_LINK_HOSTS = [
    host
    for host in _env_csv('EMAIL_AUTH_LINK_HOSTS', _auth_host_default)
    if DEBUG or host.lower().strip('[]') not in _LOCAL_AUTH_HOSTS
]
EMAIL_AUTH_DEFAULT_TTL_SECONDS = _env_int('EMAIL_AUTH_DEFAULT_TTL_SECONDS', 120)
EMAIL_AUTH_MAX_TTL_SECONDS = _env_int('EMAIL_AUTH_MAX_TTL_SECONDS', 300)
EMAIL_MESSAGE_RETENTION_DAYS = _env_int('EMAIL_MESSAGE_RETENTION_DAYS', 30)
EMAIL_IDEMPOTENCY_HOURS = _env_int('EMAIL_IDEMPOTENCY_HOURS', 24)
EMAIL_MAX_RECIPIENTS = _env_int('EMAIL_MAX_RECIPIENTS', 50)
EMAIL_MAX_BATCH_ITEMS = _env_int('EMAIL_MAX_BATCH_ITEMS', 500)
EMAIL_BROADCAST_MAX_RECIPIENTS = _env_int('EMAIL_BROADCAST_MAX_RECIPIENTS', 10000)
# Resend allows 10 requests per second per team, shared with every other call on the key.
EMAIL_RESEND_BROADCAST_RPS = _env_int('EMAIL_RESEND_BROADCAST_RPS', 4)
EMAIL_BROADCAST_STEP_SECONDS = _env_int('EMAIL_BROADCAST_STEP_SECONDS', 20)
EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED = _env_bool('EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED', True)
EMAIL_NEWSLETTER_IP_PER_HOUR = _env_int('EMAIL_NEWSLETTER_IP_PER_HOUR', 10)
EMAIL_NEWSLETTER_IP_PER_DAY = _env_int('EMAIL_NEWSLETTER_IP_PER_DAY', 10)
EMAIL_NEWSLETTER_ADDRESS_PER_DAY = _env_int('EMAIL_NEWSLETTER_ADDRESS_PER_DAY', 3)
EMAIL_NEWSLETTER_LIST_PER_HOUR = _env_int('EMAIL_NEWSLETTER_LIST_PER_HOUR', 500)
EMAIL_NEWSLETTER_LIST_PER_DAY = _env_int('EMAIL_NEWSLETTER_LIST_PER_DAY', 50)
EMAIL_NEWSLETTER_GLOBAL_PER_DAY = _env_int('EMAIL_NEWSLETTER_GLOBAL_PER_DAY', 200)
EMAIL_NEWSLETTER_RESEND_MINUTES = _env_int('EMAIL_NEWSLETTER_RESEND_MINUTES', 10)
EMAIL_NEWSLETTER_CONFIRM_HOURS = _env_int('EMAIL_NEWSLETTER_CONFIRM_HOURS', 48)
EMAIL_NEWSLETTER_PENDING_DAYS = _env_int('EMAIL_NEWSLETTER_PENDING_DAYS', 7)
# Header carrying the visitor IP. Used only when REMOTE_ADDR is on the proxy allowlist.
# Coolify (Traefik) appends the visitor IP to X-Forwarded-For. Set the header empty to use REMOTE_ADDR.
EMAIL_CLIENT_IP_HEADER = os.getenv('EMAIL_CLIENT_IP_HEADER', 'X-Forwarded-For').strip()
# With X-Forwarded-For: how many proxies in front of the service append to it.
EMAIL_CLIENT_IP_TRUSTED_PROXIES = _env_int('EMAIL_CLIENT_IP_TRUSTED_PROXIES', 1)


def _proxy_allowlist():
    networks = []
    for item in _env_csv('EMAIL_CLIENT_IP_TRUSTED_PROXY_IPS', ()):
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError as exc:
            raise ImproperlyConfigured(f'EMAIL_CLIENT_IP_TRUSTED_PROXY_IPS has an invalid address: {item}') from exc
    return tuple(networks)


# Empty until the deploy names the proxy. A header from any other peer is ignored.
EMAIL_CLIENT_IP_TRUSTED_PROXY_IPS = _proxy_allowlist()
EMAIL_TURNSTILE_VERIFY_URL = os.getenv(
    'EMAIL_TURNSTILE_VERIFY_URL', 'https://challenges.cloudflare.com/turnstile/v0/siteverify'
).strip()
EMAIL_MAX_VARIABLES_BYTES = _env_int('EMAIL_MAX_VARIABLES_BYTES', 8192)
EMAIL_COMPANY_TRANSACTIONAL_PER_HOUR = _env_int('EMAIL_COMPANY_TRANSACTIONAL_PER_HOUR', 1000)
EMAIL_RECIPIENT_AUTH_LIMIT = _env_int('EMAIL_RECIPIENT_AUTH_LIMIT', 5)
EMAIL_RECIPIENT_AUTH_WINDOW_SECONDS = _env_int('EMAIL_RECIPIENT_AUTH_WINDOW_SECONDS', 600)
# Company-wide auth budget so one tenant cannot fill the auth worker past the magic-link TTL.
EMAIL_COMPANY_AUTH_LIMIT = _env_int('EMAIL_COMPANY_AUTH_LIMIT', 30)
EMAIL_COMPANY_AUTH_WINDOW_SECONDS = _env_int('EMAIL_COMPANY_AUTH_WINDOW_SECONDS', 60)
# Template test sends from one scoped service key. 0 means no limit. The counter resets at 00:00 UTC.
EMAIL_SERVICE_TEST_SEND_DAILY_LIMIT = _env_int('EMAIL_SERVICE_TEST_SEND_DAILY_LIMIT', 50)
# Longer than the SMTP (15s) and Resend (10s) provider timeouts.
EMAIL_SEND_LEASE_SECONDS = _env_int('EMAIL_SEND_LEASE_SECONDS', 120)
EMAIL_PLATFORM_COMPANY_IDS = []
for _company_raw in os.getenv('EMAIL_PLATFORM_COMPANY_IDS', '').split(','):
    _company_raw = _company_raw.strip()
    if not _company_raw:
        continue
    try:
        EMAIL_PLATFORM_COMPANY_IDS.append(int(_company_raw))
    except ValueError as exc:
        raise ImproperlyConfigured(
            f'EMAIL_PLATFORM_COMPANY_IDS must be a comma-separated list of integers. Got: {_company_raw!r}'
        ) from exc
EMAIL_VARIABLES_KEY = os.getenv('EMAIL_VARIABLES_KEY', '').strip()
EMAIL_CREDENTIALS_KEY = os.getenv('EMAIL_CREDENTIALS_KEY', '').strip()
EMAIL_HASH_PEPPER = os.getenv('EMAIL_HASH_PEPPER', '').strip()
if DEBUG:
    if not EMAIL_VARIABLES_KEY:
        EMAIL_VARIABLES_KEY = _fernet_key_from_secret(SECRET_KEY + ':variables')
    if not EMAIL_CREDENTIALS_KEY:
        EMAIL_CREDENTIALS_KEY = _fernet_key_from_secret(SECRET_KEY + ':credentials')
    if not EMAIL_HASH_PEPPER:
        EMAIL_HASH_PEPPER = _fernet_key_from_secret(SECRET_KEY + ':pepper')

SHELLUI_WEBSITE_URL = os.getenv('SHELLUI_WEBSITE_URL', 'https://shellui.com').strip()
SHELLUI_DOCS_URL = os.getenv('SHELLUI_DOCS_URL', 'https://docs.shellui.com').strip()
SHELLUI_PLAYGROUND_URL = os.getenv('SHELLUI_PLAYGROUND_URL', 'https://playground.shellui.com').strip()
SHELLUI_EMAIL_DOCS_URL = os.getenv('SHELLUI_EMAIL_DOCS_URL', 'https://docs.shellui.com/email').strip()
SHELLUI_IDENTITY_DOCS_URL = os.getenv(
    'SHELLUI_IDENTITY_DOCS_URL', 'https://docs.shellui.com/identity'
).strip()
SHELLUI_GITHUB_EMAIL_URL = os.getenv(
    'SHELLUI_GITHUB_EMAIL_URL', 'https://github.com/shellui/email-service'
).strip()

if not DEBUG:
    _production_config_errors = []
    if len(SECRET_KEY) < 50 or SECRET_KEY.startswith('django-insecure-') or 'change-me' in SECRET_KEY:
        # Never print the value. generate_env prints a strong key.
        _production_config_errors.append(
            'SECRET_KEY is shorter than 50 characters or a known placeholder when DEBUG=false. '
            'Run: python manage.py generate_env'
        )
    if not IDENTITY_ISSUER:
        _production_config_errors.append(
            'IDENTITY_ISSUER is required when DEBUG=false. '
            'Set it to identity-service JWT_ISSUER (for example https://id.shellui.com).'
        )
    if not IDENTITY_AUDIENCE:
        _production_config_errors.append(
            'IDENTITY_AUDIENCE is required when DEBUG=false. '
            'Set it to identity-service JWT_AUDIENCE (typically shellui).'
        )
    if not POSTGRES_DATABASE_URL:
        _production_config_errors.append(
            'POSTGRES_DATABASE_URL is required when DEBUG=false. SQLite is for local development only.'
        )
    if not REDIS_URL:
        _production_config_errors.append(
            'REDIS_URL is required when DEBUG=false. Rate limits and lane counters need a shared cache.'
        )
    if not os.getenv('EMAIL_CREDENTIALS_KEY', '').strip():
        _production_config_errors.append('EMAIL_CREDENTIALS_KEY is required when DEBUG=false.')
    if not os.getenv('EMAIL_VARIABLES_KEY', '').strip():
        _production_config_errors.append('EMAIL_VARIABLES_KEY is required when DEBUG=false.')
    if not os.getenv('EMAIL_HASH_PEPPER', '').strip():
        _production_config_errors.append('EMAIL_HASH_PEPPER is required when DEBUG=false.')
    if IDENTITY_JWKS_DOCUMENT is None and not _identity_jwks_env_configured():
        _production_config_errors.append(
            'IDENTITY_JWKS, IDENTITY_JWKS_FILE, IDENTITY_JWKS_URL, or IDENTITY_SERVICE_URL '
            'is required when DEBUG=false. Pin the JWKS or set a fetch URL.'
        )
    if _production_config_errors:
        raise ImproperlyConfigured('\n'.join(_production_config_errors))

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'request_id': {
            '()': 'config.request_context.RequestIdFilter',
        },
        'redact_token_paths': {
            '()': 'config.log_redaction.RedactTokenPathsFilter',
        },
    },
    'formatters': {
        'console': {
            '()': 'shellui_django.telemetry.TraceContextFormatter',
            'format': '{asctime} {levelname} [{name}] [req={request_id}] trace_id={trace_id} span_id={span_id} {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'console',
            'filters': ['request_id', 'redact_token_paths'],
        },
    },
    'root': {
        'handlers': ['console'],
        'level': LOG_LEVEL,
    },
    'loggers': {
        'django': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'django.request': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'django.server': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'apps': {'handlers': ['console'], 'level': LOG_LEVEL, 'propagate': False},
        'config': {'handlers': ['console'], 'level': LOG_LEVEL, 'propagate': False},
        'gunicorn.error': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'gunicorn.access': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        # Celery's own DEBUG output is internals only, so it stops at INFO.
        'celery': {
            'handlers': ['console'],
            'level': 'INFO' if LOG_LEVEL == 'DEBUG' else LOG_LEVEL,
            'propagate': False,
        },
        # "Task received" and "Task succeeded" lines every minute are noise. Failures
        # are still logged as errors. LOG_LEVEL=DEBUG shows them.
        'celery.app.trace': {
            'handlers': ['console'],
            'level': 'INFO' if LOG_LEVEL == 'DEBUG' else 'WARNING',
            'propagate': False,
        },
        'celery.worker.strategy': {
            'handlers': ['console'],
            'level': 'INFO' if LOG_LEVEL == 'DEBUG' else 'WARNING',
            'propagate': False,
        },
    },
}

SENTRY_DSN = os.getenv('SENTRY_DSN', '').strip()
SENTRY_ENVIRONMENT = os.getenv('SENTRY_ENVIRONMENT', '').strip() or (
    'development' if DEBUG else 'production'
)
SENTRY_RELEASE = os.getenv('SENTRY_RELEASE', '').strip() or VERSION
SENTRY_TRACES_SAMPLE_RATE = _env_float('SENTRY_TRACES_SAMPLE_RATE', 0.0)

if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    from config.sentry_scrub import sentry_options

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
        environment=SENTRY_ENVIRONMENT,
        release=SENTRY_RELEASE,
        traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
        attach_stacktrace=True,
        **sentry_options(),
    )

# Company deletion (apps/actions/company_deletion.py). email-service stores no files, so no blob hook.
COMPANY_DELETION_BLOB_HOOK = ''

# A failing log call must never print its arguments (headers, tokens) to stderr.
logging.raiseExceptions = False

# RS256 key this service signs internal MCP assertions to Identity with (config/service_signing.py).
# Identity trusts it from EMAIL_SERVICE_ISSUER and reads the public key at /.well-known/jwks.json.
from config.service_signing import read_signing_pem  # noqa: E402

MCP_SIGNING_KEY_PEM = read_signing_pem(
    value=os.getenv('EMAIL_SERVICE_SIGNING_KEY', ''),
    file_path=os.getenv('EMAIL_SERVICE_SIGNING_KEY_FILE', '').strip(),
    base_dir=BASE_DIR,
)
MCP_SIGNING_ISSUER = os.getenv('EMAIL_SERVICE_ISSUER', '').strip().rstrip('/')
