import base64
import binascii
import hashlib
import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from .database import postgres_from_url

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("DJANGO_DEBUG") == "1"
ATLAS_STAGING = os.environ.get("ATLAS_STAGING") == "1"
RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip().lower()
RAILWAY_HOST = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip().lower()
STAGING_HOST = RENDER_HOST or RAILWAY_HOST
if ATLAS_STAGING:
    if RENDER_HOST and RAILWAY_HOST:
        raise ImproperlyConfigured("Choose only one staging hosting provider")
    suffix = ".onrender.com" if RENDER_HOST else ".up.railway.app"
    if not STAGING_HOST.endswith(suffix) or "/" in STAGING_HOST or ":" in STAGING_HOST:
        raise ImproperlyConfigured("Staging requires its assigned hosting provider hostname")


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
# Hosting can provide a persistent 256-bit base64 secret (44 characters).
# Derive a domain-separated 64-character Django key without reducing entropy.
if not SECRET_KEY and ATLAS_STAGING:
    seed = os.environ.get("ATLAS_STAGING_SECRET_SEED", "")
    try:
        raw_seed = base64.b64decode(seed, validate=True)
    except (binascii.Error, ValueError):
        raw_seed = b""
    if len(raw_seed) == 32 and len(set(raw_seed)) >= 16:
        SECRET_KEY = hashlib.sha256(b"artisan-atlas-staging:django-key:v1:" + raw_seed).hexdigest()
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required")
    SECRET_KEY = "local-development-only-not-for-production"
if not DEBUG and (
    len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-")
):
    raise ImproperlyConfigured("Production DJANGO_SECRET_KEY must be a strong managed secret")
ALLOWED_HOSTS = [
    host.strip().lower()
    for host in os.environ.get(
        "DJANGO_ALLOWED_HOSTS",
        STAGING_HOST if ATLAS_STAGING else ("localhost,127.0.0.1" if DEBUG else ""),
    ).split(",")
    if host.strip()
]
if not DEBUG and (
    not ALLOWED_HOSTS
    or any(
        "*" in host or host.startswith(".") or "/" in host or ":" in host or " " in host
        for host in ALLOWED_HOSTS
    )
):
    raise ImproperlyConfigured("Explicit production DJANGO_ALLOWED_HOSTS required")
PUBLIC_ORIGIN = os.environ.get(
    "PUBLIC_ORIGIN",
    (
        f"https://{STAGING_HOST}"
        if ATLAS_STAGING
        else ("http://127.0.0.1:8000" if DEBUG else "https://artisanatlas.in")
    ),
).rstrip("/")
origin = urlsplit(PUBLIC_ORIGIN)
if (
    origin.scheme not in ("http", "https")
    or not origin.hostname
    or origin.username
    or origin.password
    or origin.path
    or origin.query
    or origin.fragment
):
    raise ImproperlyConfigured(
        "PUBLIC_ORIGIN must be an origin, without path, credentials, query or fragment"
    )
if not DEBUG and (origin.scheme != "https" or origin.hostname not in ALLOWED_HOSTS):
    raise ImproperlyConfigured(
        "Production PUBLIC_ORIGIN must use HTTPS and an explicitly allowed hostname"
    )
INSTALLED_APPS = [
    "atlas.security_apps.AtlasAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "atlas",
    "founding_network.apps.FoundingNetworkConfig",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "axes",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "atlas.evidence_middleware.EvidenceRequestMiddleware",
    "founding_network.middleware.CRMImportMiddleware",
    "atlas.middleware.StagingNoIndexMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
if os.environ.get("DATABASE_URL"):
    if os.environ.get("POSTGRES_HOST"):
        raise ImproperlyConfigured("Use DATABASE_URL or split POSTGRES configuration, not both")
    DATABASES = {
        "default": postgres_from_url(os.environ["DATABASE_URL"], debug=DEBUG, staging=ATLAS_STAGING)
    }
elif os.environ.get("POSTGRES_HOST"):
    required = ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise ImproperlyConfigured("Missing PostgreSQL configuration: " + ", ".join(missing))
    sslmode = os.environ.get("POSTGRES_SSLMODE", "require")
    if not DEBUG and sslmode not in ("require", "verify-ca", "verify-full"):
        raise ImproperlyConfigured("Production PostgreSQL must use TLS")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ["POSTGRES_USER"],
            "PASSWORD": os.environ["POSTGRES_PASSWORD"],
            "HOST": os.environ["POSTGRES_HOST"],
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "OPTIONS": {"sslmode": sslmode},
        }
    }
elif DEBUG:
    DATABASES = {
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    }
else:
    raise ImproperlyConfigured(
        "Configure PostgreSQL for production; local SQLite is development only"
    )
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + n}
    for n in [
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    ]
]
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
# Enable only behind a trusted proxy that overwrites this header.
if os.environ.get("TRUST_PROXY_HTTPS") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# HSTS for subdomains and preload are opt-in after independently validating
# other services and obtaining approval for the long-lived policy.
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG and os.environ.get("DJANGO_HSTS_SUBDOMAINS") == "1"
SECURE_HSTS_PRELOAD = (
    SECURE_HSTS_INCLUDE_SUBDOMAINS and os.environ.get("DJANGO_HSTS_PRELOAD") == "1"
)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 3600
SESSION_SAVE_EVERY_REQUEST = True
SECURE_CONTENT_TYPE_NOSNIFF = True

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
AXES_HANDLER = "axes.handlers.database.AxesDatabaseHandler"
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_SENSITIVE_PARAMETERS = ["password", "otp_token", "otp_device"]
# Group provisioning stays fail-closed until object/field gates have passed review.
ATLAS_ROLE_POLICY_ENFORCED = os.environ.get("ATLAS_ROLE_POLICY_ENFORCED") == "1"

# One-time founder activation; disabled unless an independently managed token is
# provided. Never set this token in Git or expose it in logs/URLs.
ATLAS_BOOTSTRAP_ENABLED = os.environ.get("ATLAS_BOOTSTRAP_ENABLED") == "1"
ATLAS_BOOTSTRAP_TOKEN = os.environ.get("ATLAS_BOOTSTRAP_TOKEN", "")

# Evidence endpoints remain unavailable until a private durable provider is
# configured and independently verified. The local path is development-only.
ATLAS_EVIDENCE_ENABLED = os.environ.get("ATLAS_EVIDENCE_ENABLED") == "1"
ATLAS_EVIDENCE_ALLOW_LOCAL = os.environ.get("ATLAS_EVIDENCE_ALLOW_LOCAL") == "1"
ATLAS_EVIDENCE_PDF_ENABLED = os.environ.get("ATLAS_EVIDENCE_PDF_ENABLED") == "1"
ATLAS_EVIDENCE_PRIVATE_BACKEND_VERIFIED = (
    os.environ.get("ATLAS_EVIDENCE_PRIVATE_BACKEND_VERIFIED") == "1"
)
ATLAS_EVIDENCE_LOCAL_ROOT = os.environ.get("ATLAS_EVIDENCE_LOCAL_ROOT", "")

# Public intake is explicitly opt-in after migration, deployment and receipt verification.
ATLAS_PUBLIC_ENQUIRIES_ENABLED = os.environ.get("ATLAS_PUBLIC_ENQUIRIES_ENABLED") == "1"
