"""Settings for the MiniZinc grader. All secrets come from the environment (.env on the server)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    return env(name, str(default)).lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    return [x.strip() for x in env(name, default).split(',') if x.strip()]


DEBUG = env_bool('DJANGO_DEBUG', False)
SECRET_KEY = env('DJANGO_SECRET_KEY', 'dev-only-insecure-key' if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError('DJANGO_SECRET_KEY is required when DJANGO_DEBUG is off')

PUBLIC_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', '')
ALLOWED_HOSTS = PUBLIC_HOSTS + ['localhost', '127.0.0.1']   # local names: container health checks
CSRF_TRUSTED_ORIGINS = [f'https://{h}' for h in PUBLIC_HOSTS]

INSTALLED_APPS = [
    'django.contrib.admin.apps.SimpleAdminConfig',  # our own OTP-aware site in core.admin
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django_otp',
    'django_otp.plugins.otp_totp',
    'core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django_otp.middleware.OTPMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.middleware.SecurityHeadersMiddleware',
    'core.accounts.ForcePasswordChangeMiddleware',
]

ROOT_URLCONF = 'grader.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.views.site_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'grader.wsgi.application'

if env('POSTGRES_HOST'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'HOST': env('POSTGRES_HOST'),
            'PORT': env('POSTGRES_PORT', '5432'),
            'NAME': env('POSTGRES_DB', 'grader'),
            'USER': env('POSTGRES_USER', 'grader'),
            'PASSWORD': env('POSTGRES_PASSWORD'),
            'CONN_MAX_AGE': 60,
        }
    }
else:  # local development / unit tests only
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}

AUTH_USER_MODEL = 'core.User'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
]
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'

LANGUAGE_CODE = 'th'
TIME_ZONE = 'Asia/Bangkok'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Uploads: student models are small text files
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
MAX_SUBMISSION_BYTES = int(env('MAX_SUBMISSION_BYTES', 256 * 1024))

# --- security (behind Caddy, which terminates TLS) ---
SECURE = env_bool('DJANGO_SECURE', not DEBUG)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SESSION_COOKIE_SECURE = SECURE
CSRF_COOKIE_SECURE = SECURE
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30 if SECURE else 0
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

# --- login ---
AUTHENTICATION_BACKENDS = ['core.accounts.StudentIdOrEmailBackend']
LOGIN_MAX_FAILURES = int(env('LOGIN_MAX_FAILURES', 8))      # per account (and ×5 per IP) …
LOGIN_LOCKOUT_SEC = int(env('LOGIN_LOCKOUT_SEC', 15 * 60))  # … within this window → temporarily blocked
# staff must pass TOTP (2FA) for /admin/; set up at /account/2fa/
ADMIN_REQUIRE_OTP = env_bool('ADMIN_REQUIRE_OTP', True)
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.db.DatabaseCache', 'LOCATION': 'cache'}}

# --- judge ---
# 'docker' = sandboxed (production). 'local' = run the host's minizinc directly, for development only.
JUDGE_BACKEND = env('JUDGE_BACKEND', 'docker')
if JUDGE_BACKEND not in ('docker', 'local') or (JUDGE_BACKEND == 'local' and not DEBUG):
    raise RuntimeError('JUDGE_BACKEND=local is allowed only with DJANGO_DEBUG=1')
RUNNER_IMAGE = env('RUNNER_IMAGE', 'minizinc-grader-runner:local')
DOCKER_BIN = env('DOCKER_BIN', 'docker')
JUDGE_MEMORY_MB = int(env('JUDGE_MEMORY_MB', 600))
JUDGE_GRACE_SEC = int(env('JUDGE_GRACE_SEC', 10))
JUDGE_DEFAULT_SOLVER = env('JUDGE_DEFAULT_SOLVER', 'gecode')
JUDGE_DEFAULT_TIME_LIMIT_MS = int(env('JUDGE_DEFAULT_TIME_LIMIT_MS', 10000))
JUDGE_CHECKER_TIME_LIMIT_SEC = int(env('JUDGE_CHECKER_TIME_LIMIT_SEC', 30))
MINIZINC_VERSION = env('MINIZINC_VERSION', '2.11')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': env('LOG_LEVEL', 'INFO')},
}
