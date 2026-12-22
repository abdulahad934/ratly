"""Django settings. Secrets come from .env; brand details from store_config.py."""
import mimetypes
import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse_lazy
from django.utils.autoreload import autoreload_started

import store_config

from . import env_file

BASE_DIR = Path(__file__).resolve().parent.parent
env_file.load(BASE_DIR / ".env")
autoreload_started.connect(env_file.watch, dispatch_uid="env-file")


def env(name, default=""):
    return os.environ.get(name, "").strip() or default


def env_bool(name, default=False):
    return env(name, str(default)).lower() in ("1", "true", "yes", "on")


DEBUG = env_bool("DEBUG", False)
SECRET_KEY = env("SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY is missing. Copy .env.example to .env and set it.")
ALLOWED_HOSTS = [h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
# On Render, the service's own address (something.onrender.com) is given in RENDER_EXTERNAL_HOSTNAME.
RENDER_HOST = env("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOST and RENDER_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_HOST)
# Your own domain(s) connected to the host, for example CUSTOM_DOMAINS=avenzonet.com,www.avenzonet.com.
# Added to the hosts above (which keep working) and trusted for HTTPS form posts such as sign-in.
CUSTOM_DOMAINS = [h.strip().lower() for h in env("CUSTOM_DOMAINS").split(",") if h.strip()]
ALLOWED_HOSTS += [h for h in CUSTOM_DOMAINS if h not in ALLOWED_HOSTS]
SITE_URL = env("SITE_URL", f"https://{RENDER_HOST}" if RENDER_HOST else "http://127.0.0.1:8000").rstrip("/")
# Preview website (for showing the shop to people): a banner on every page, no orders or payments, hidden from
# search engines. Off unless PREVIEW_MODE=True.
PREVIEW_MODE = env_bool("PREVIEW_MODE", False)
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(
    [SITE_URL] + [f"https://{h}" for h in ([RENDER_HOST] if RENDER_HOST else []) + CUSTOM_DOMAINS]))
TRUSTED_PROXY_COUNT = int(env("TRUSTED_PROXY_COUNT", "0"))
SERVE_MEDIA = DEBUG or env_bool("SERVE_MEDIA", False)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "rest_framework",
    "apps.core",
    "apps.accounts",
    "apps.catalog",
    "apps.cart",
    "apps.orders",
    "apps.payments",
    "apps.stock",
    "apps.couriers",
    "apps.finance",
    "apps.marketing",
    "apps.marketplace",
    "apps.dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "apps.core.middleware.PreviewModeMiddleware",
    "apps.dashboard.middleware.StaffSessionMiddleware",
    "apps.marketing.middleware.VisitMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {
        "context_processors": [
            "django.template.context_processors.request",
            "django.contrib.auth.context_processors.auth",
            "django.contrib.messages.context_processors.messages",
            "apps.core.context_processors.store",
            "apps.marketplace.context_processors.market",
        ],
        "builtins": ["apps.core.templatetags.store", "django.templatetags.static"],
    },
}]

def _database_url(url):
    """postgres://user:password@host:port/name?sslmode=require (the form Render and most hosts give)."""
    from urllib.parse import parse_qs, unquote, urlsplit
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql"):
        raise ImproperlyConfigured("DATABASE_URL must start with postgres:// or postgresql://")
    options = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    return {"ENGINE": "django.db.backends.postgresql", "NAME": unquote(parts.path.lstrip("/")),
            "USER": unquote(parts.username or ""), "PASSWORD": unquote(parts.password or ""),
            "HOST": parts.hostname or "", "PORT": str(parts.port or 5432), "OPTIONS": options,
            "CONN_MAX_AGE": 60, "CONN_HEALTH_CHECKS": True}


if env("DATABASE_URL"):
    DATABASES = {"default": _database_url(env("DATABASE_URL"))}
elif env("POSTGRES_DB"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB"),
        "USER": env("POSTGRES_USER"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": env("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        # IMMEDIATE makes concurrent checkouts queue instead of failing.
        "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
    }}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = reverse_lazy("accounts:login")
LOGIN_REDIRECT_URL = reverse_lazy("accounts:dashboard")
LOGOUT_REDIRECT_URL = reverse_lazy("core:home")

LANGUAGE_CODE = "en"
TIME_ZONE = "Asia/Dhaka"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = Path(env("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": (
        "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    )},
}
MAX_IMAGE_UPLOAD_MB = 8
# Some Windows computers do not know these photo types; without them, photos are sent as "unknown file".
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/avif", ".avif")
# Exports and backups contain customer data: kept outside the public media folder, downloaded only after a
# permission check.
PRIVATE_DIR = Path(env("PRIVATE_DIR", str(BASE_DIR / "private")))
BACKUP_DIR = Path(env("BACKUP_DIR", str(BASE_DIR / "backups" / "automatic")))
WHITENOISE_USE_FINDERS = DEBUG  # lets the local server send static files without collectstatic

# Redis when available (shared by all server processes); otherwise memory in this process.
if env("REDIS_URL"):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": env("REDIS_URL"),
                          "TIMEOUT": 300}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "TIMEOUT": 300,
                          "OPTIONS": {"MAX_ENTRIES": 5000}}}
# The local server runs background jobs in a thread. In production run "manage.py run_worker" instead.
JOBS_IN_PROCESS = env_bool("JOBS_IN_PROCESS", True)

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 24,
}

# --- Email ---
EMAIL_HOST = env("EMAIL_HOST")
EMAIL_BACKEND = f"django.core.mail.backends.{'smtp' if EMAIL_HOST else 'console'}.EmailBackend"
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", store_config.CONTACT["email"])

# --- Payments (a method stays switched off until all its credentials are present; always off on a preview) ---
BKASH = {
    "sandbox": env_bool("BKASH_SANDBOX", True),
    "app_key": env("BKASH_APP_KEY"),
    "app_secret": env("BKASH_APP_SECRET"),
    "username": env("BKASH_USERNAME"),
    "password": env("BKASH_PASSWORD"),
}
NAGAD = {
    "sandbox": env_bool("NAGAD_SANDBOX", True),
    "merchant_id": env("NAGAD_MERCHANT_ID"),
    "merchant_number": env("NAGAD_MERCHANT_NUMBER"),
    "gateway_public_key": env("NAGAD_GATEWAY_PUBLIC_KEY"),
    "merchant_private_key": env("NAGAD_MERCHANT_PRIVATE_KEY"),
}

# --- Couriers (each stays switched off until its credentials are present) ---
COURIERS = {
    "steadfast": {"api_key": env("STEADFAST_API_KEY"), "secret_key": env("STEADFAST_SECRET_KEY")},
    "pathao": {"sandbox": env_bool("PATHAO_SANDBOX", True), "client_id": env("PATHAO_CLIENT_ID"),
               "client_secret": env("PATHAO_CLIENT_SECRET"), "username": env("PATHAO_USERNAME"),
               "password": env("PATHAO_PASSWORD"), "store_id": env("PATHAO_STORE_ID")},
    "redx": {"sandbox": env_bool("REDX_SANDBOX", True), "token": env("REDX_API_TOKEN")},
}

# --- Text messages (BulkSMSBD-style HTTP API; empty = switched off) ---
# Google sign-in (OpenID Connect). Create a "Web application" OAuth client in Google Cloud Console and put the
# values in .env; with either missing, the Google buttons stay hidden. Only the openid, email and profile scopes are used.
GOOGLE_OAUTH = {"client_id": env("GOOGLE_CLIENT_ID"), "client_secret": env("GOOGLE_CLIENT_SECRET")}
# Facebook sign-in (apps/accounts/social.py). With either value missing the Facebook button shows "not available".
FACEBOOK_OAUTH = {"client_id": env("FACEBOOK_APP_ID"), "client_secret": env("FACEBOOK_APP_SECRET"),
                  "version": env("FACEBOOK_GRAPH_VERSION", "v26.0")}

SMS = {"api_url": env("SMS_API_URL", "https://bulksmsbd.net/api/smsapi"), "api_key": env("SMS_API_KEY"),
       "sender_id": env("SMS_SENDER_ID"),
       "code_daily_limit": int(env("SMS_CODE_DAILY_LIMIT", "300"))}  # sign-in codes a day for the whole shop

if PREVIEW_MODE:
    # A preview never takes money, books parcels or sends text messages, whatever is in its environment.
    for _conf in (BKASH, NAGAD, *COURIERS.values()):
        for _key in _conf:
            if _key != "sandbox":
                _conf[_key] = ""
    SMS["api_key"] = ""
if sys.argv[1:2] == ["test"]:
    # Automated tests never use the real sign-in or SMS accounts; each test sets the made-up values it needs.
    GOOGLE_OAUTH.update(client_id="", client_secret="")
    FACEBOOK_OAUTH.update(client_id="", client_secret="")
    SMS.update(api_key="", sender_id="")

# --- Security ---
STAFF_IDLE_MINUTES = int(env("STAFF_IDLE_MINUTES", "60"))  # staff are signed out after this long without activity
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
# Product cards: step through the photos automatically while the mouse is over a card (off by default).
MARKET_CARD_HOVER_AUTOPLAY = env_bool("MARKET_CARD_HOVER_AUTOPLAY")
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
if SITE_URL.startswith("https://"):
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = int(env("SECURE_HSTS_SECONDS", str(60 * 60 * 24 * 30)))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
    if TRUSTED_PROXY_COUNT:
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# --- Logging and error reports ---
# On the server, systemd keeps everything written here (see "journalctl -u <name>-web"). Server errors (500) are
# also emailed to ADMIN_EMAILS when email (SMTP) is set up, and sent to Sentry when SENTRY_DSN is set.
ADMINS = [(a.strip(), a.strip()) for a in env("ADMIN_EMAILS").split(",") if a.strip()]
SERVER_EMAIL = env("SERVER_EMAIL", DEFAULT_FROM_EMAIL)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "filters": {"production": {"()": "django.utils.log.RequireDebugFalse"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
        "mail_admins": {"class": "django.utils.log.AdminEmailHandler", "level": "ERROR", "filters": ["production"]},
    },
    "loggers": {
        "apps": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
        "django": {"handlers": ["console"], "level": "WARNING"},
        "django.request": {"handlers": ["console", "mail_admins"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["console", "mail_admins"], "level": "WARNING", "propagate": False},
    },
}

if env("SENTRY_DSN"):
    import sentry_sdk  # installed from requirements-server.txt
    sentry_sdk.init(dsn=env("SENTRY_DSN"), environment=env("SENTRY_ENVIRONMENT", "production"),
                    send_default_pii=False, traces_sample_rate=0.0)  # errors only; no customer details
