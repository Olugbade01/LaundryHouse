"""
Settings for the Adewumi LaundryHouse project.

Secrets and machine-specific values come from the .env file (never committed).
See .env.example for the list of keys.
"""

import sys
from datetime import timedelta
from pathlib import Path

import environ
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent

# Read .env from the project root. Real environment variables take priority.
env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, []),
)
environ.Env.read_env(BASE_DIR / ".env")

# The one place the business name is defined. Use it everywhere a person sees the name.
BUSINESS_NAME = "Adewumi LaundryHouse"

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
TESTING = "test" in sys.argv[1:2]

# On Render, the app's own address is provided automatically (e.g. adewumi-laundryhouse.onrender.com).
RENDER_HOSTNAME = env("RENDER_EXTERNAL_HOSTNAME", default="")
if RENDER_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_HOSTNAME)


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "social_django",
    # Project apps
    "apps.core",
    "apps.accounts",
    "apps.audit",
    "apps.catalog",
    "apps.orders",
    "apps.finance",
    "apps.dashboard",
    "apps.portal",
    "apps.notifications",
    "apps.website",
    "apps.importer",
]

# Custom user: email login. Must stay set before any migration exists.
AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "apps.core.middleware.HealthCheckMiddleware",  # first: /healthz needs nothing else
    "apps.core.middleware.ServerHeaderMiddleware",  # remove Server: gunicorn before anything else touches the response
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    # Serves CSS/JS/images efficiently in production (no separate file server needed).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Enforces a single active session for the owner.
    "apps.core.middleware.SingleSessionMiddleware",
    # Adds Cache-Control: no-store, private for authenticated users.
    "apps.core.middleware.NoCachePrivateMiddleware",
    # Must be last: blocks locked-out logins.
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "laundryhouse.urls"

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
                "apps.core.context_processors.business",
                "apps.accounts.context_processors.roles",
                "apps.notifications.context_processors.unread",
                "apps.website.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "laundryhouse.wsgi.application"


# Database: PostgreSQL only. Locally the DB_* values in .env are used; when hosted, one
# DATABASE_URL (e.g. from Neon, with ?sslmode=require) is used instead.

if env("DATABASE_URL", default=""):
    DATABASES = {"default": env.db_url("DATABASE_URL")}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("DB_NAME"),
            "USER": env("DB_USER"),
            "PASSWORD": env("DB_PASSWORD"),
            "HOST": env("DB_HOST", default="localhost"),
            "PORT": env("DB_PORT", default="5432"),
            "OPTIONS": {
                # Require SSL on remote hosts; allow unencrypted on localhost.
                "sslmode": env("DB_SSLMODE", default="prefer"),
            },
        }
    }
DATABASES["default"].update({
    # Each request runs in one database transaction, so a failed
    # request never leaves half-saved orders or payments behind.
    "ATOMIC_REQUESTS": True,
    # Reuse connections briefly; check they still work (Neon closes idle ones).
    "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=0),
    "CONN_HEALTH_CHECKS": True,
    # The test runner uses a dedicated role (CREATEDB) so the app role itself never needs it.
    "TEST": {"USER": env("DB_TEST_USER", default=env("DB_USER", default="") + "_test")},
})

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Passwords

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Argon2 is the strongest available hasher. Install argon2-cffi (already a transitive dep via social-auth).
# Existing PBKDF2 passwords are re-hashed to Argon2 automatically on the user's next login.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",  # for existing passwords
]

# Tests only: a fast password hasher (the real one is slow on purpose).
if "test" in sys.argv[1:2]:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


# Login

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # must be first: refuses locked-out logins
    "apps.accounts.backends.VerifiedEmailBackend",
    "social_core.backends.google.GoogleOAuth2",
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "portal:start"  # staff go on to the dashboard, customers to their orders
LOGOUT_REDIRECT_URL = "home"
PASSWORD_RESET_TIMEOUT = 60 * 60  # reset links expire after 1 hour

# Sessions expire after 8 hours of inactivity. The timer resets on every request so active
# users are never interrupted, but an abandoned device is logged out automatically.
SESSION_COOKIE_AGE = 60 * 60 * 8
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_HTTPONLY = True  # JavaScript cannot read the session cookie (Django default, stated explicitly)

# Login rate-limiting (django-axes): 5 failures for the same email + IP
# address lock that pair out for 15 minutes.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_USERNAME_CALLABLE = "apps.accounts.backends.axes_username"
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "accounts/locked_out.html"
# Lockouts and rate limits use the same visitor address (see CLIENT_IP_HEADER below).
AXES_CLIENT_IP_CALLABLE = "apps.core.ratelimit.client_ip"

# Which request header holds the visitor's real address when the app runs behind the host's
# proxy, e.g. HTTP_CF_CONNECTING_IP. Empty = the direct connection address (REMOTE_ADDR).
# Only set this to a header the proxy always overwrites, or visitors could fake their address.
CLIENT_IP_HEADER = env("CLIENT_IP_HEADER", default="")


# Google OAuth2 (social-auth-app-django). Credentials from Google Cloud Console.
SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = env("GOOGLE_OAUTH2_CLIENT_ID", default="")
SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET = env("GOOGLE_OAUTH2_CLIENT_SECRET", default="")
# Only request email and basic profile — the minimum needed.
SOCIAL_AUTH_GOOGLE_OAUTH2_SCOPE = [
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
# Use our custom pipeline that creates/links accounts properly.
SOCIAL_AUTH_PIPELINE = (
    "social_core.pipeline.social_auth.social_details",
    "social_core.pipeline.social_auth.social_uid",
    "social_core.pipeline.social_auth.auth_allowed",
    "social_core.pipeline.social_auth.social_user",
    "social_core.pipeline.user.get_username",
    "apps.accounts.social_pipeline.get_or_create_user",   # custom: find by email or create
    "social_core.pipeline.social_auth.associate_user",
    "social_core.pipeline.social_auth.load_extra_data",
    "apps.accounts.social_pipeline.mark_email_verified",  # custom: set email_verified_at
)
SOCIAL_AUTH_LOGIN_REDIRECT_URL = "portal:start"
SOCIAL_AUTH_NEW_USER_REDIRECT_URL = "portal:start"
SOCIAL_AUTH_LOGIN_ERROR_URL = "login"
# Store the OAuth state in the session, not the database (simpler, no extra table needed).
SOCIAL_AUTH_STRATEGY = "social_django.strategy.DjangoStrategy"
SOCIAL_AUTH_STORAGE = "social_django.models.DjangoStorage"


# Cache in PostgreSQL (used by rate limits). Create once with: python manage.py createcachetable

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "cache_table",
    }
}


# Language and time: the shop is in Nigeria.

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, images)

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # In production: compressed files with version stamps in their names, cached by browsers.
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG or TESTING
        else "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
# Uploaded invoice PDFs are stored in the database (hosted disks are wiped on restart),
# so there is no MEDIA_ROOT.


# Security. Strict when DEBUG is off (hosted); relaxed locally so http://127.0.0.1 works.

CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
if RENDER_HOSTNAME:
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_HOSTNAME}")
if env.bool("BEHIND_HTTPS_PROXY", default=False):
    # The host's proxy handles HTTPS and tells Django with this header.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=not DEBUG)
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0 if DEBUG else 60 * 60 * 24 * 30)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
# HSTS for subdomains/preload is only right on our own domain (not on *.onrender.com, which we
# don't control). Revisit when a custom domain is added.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
# Content Security Policy: the browser only runs scripts and loads files from this site.
# Inline styles are allowed (a few templates use style=""); inline scripts are not.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "img-src": [CSP.SELF, "data:", "maps.gstatic.com", "*.googleapis.com", "*.googleusercontent.com"],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "frame-src": ["https://maps.google.com", "https://accounts.google.com"],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF, "https://accounts.google.com"],
    "frame-ancestors": [CSP.NONE],
}
# The Django admin lives at a less guessable address when hosted (still protected by login lockouts).
ADMIN_URL = env("ADMIN_URL", default="admin/")


# Email: printed to the terminal during development. When EMAIL_HOST is set (e.g. Brevo's
# smtp-relay.brevo.com), real email is sent over SMTP with TLS.

# Start of links in emails, e.g. https://example.com (no slash at the end).
SITE_URL = env("SITE_URL", default=f"https://{RENDER_HOSTNAME}" if RENDER_HOSTNAME else "http://127.0.0.1:8000").rstrip("/")

DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Adewumi LaundryHouse <no-reply@localhost>")

if env("BREVO_API_KEY", default=""):
    # Brevo HTTP API (works on Render free plan — no SMTP ports needed).
    INSTALLED_APPS += ["anymail"]
    MAILERS = {
        "default": {
            "BACKEND": "anymail.backends.brevo.EmailBackend",
        },
    }
    ANYMAIL = {
        "BREVO_API_KEY": env("BREVO_API_KEY"),
    }
elif env("EMAIL_HOST", default=""):
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": env("EMAIL_HOST"),
                "port": env.int("EMAIL_PORT", default=587),
                "username": env("EMAIL_HOST_USER"),
                "password": env("EMAIL_HOST_PASSWORD"),
                "use_tls": True,
                "timeout": 15,
            },
        },
    }
else:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.console.EmailBackend",
        },
    }


# Logging: errors and warnings go to the console, where the host shows them.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {"apps": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}
