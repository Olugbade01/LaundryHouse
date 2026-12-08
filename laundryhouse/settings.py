"""
Settings for the Adewumi LaundryHouse project.

Secrets and machine-specific values come from the .env file (never committed).
See .env.example for the list of keys.
"""

import sys
from datetime import timedelta
from pathlib import Path

import environ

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


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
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
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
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


# Database: PostgreSQL only. Values come from .env.

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME"),
        "USER": env("DB_USER"),
        "PASSWORD": env("DB_PASSWORD"),
        "HOST": env("DB_HOST", default="localhost"),
        "PORT": env("DB_PORT", default="5432"),
        # Each request runs in one database transaction, so a failed
        # request never leaves half-saved orders or payments behind.
        "ATOMIC_REQUESTS": True,
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Passwords

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Tests only: a fast password hasher (the real one is slow on purpose).
if "test" in sys.argv[1:2]:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


# Login

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # must be first: refuses locked-out logins
    "apps.accounts.backends.VerifiedEmailBackend",
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "portal:start"  # staff go on to the dashboard, customers to their orders
LOGOUT_REDIRECT_URL = "home"
PASSWORD_RESET_TIMEOUT = 60 * 60  # reset links expire after 1 hour

# Login rate-limiting (django-axes): 5 failures for the same email + IP
# address lock that pair out for 15 minutes.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_USERNAME_CALLABLE = "apps.accounts.backends.axes_username"
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "accounts/locked_out.html"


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

# Uploaded files (old invoice PDFs). Private: there is deliberately no public MEDIA_URL route;
# files are only served by owner-only views. Include this folder in backups (Phase 10).
MEDIA_ROOT = BASE_DIR / "media"


# Email: printed to the terminal during development.
# The real email provider is chosen with hosting (Phase 10).

# Start of links in emails, e.g. https://example.com (no slash at the end).
SITE_URL = env("SITE_URL", default="http://127.0.0.1:8000").rstrip("/")

DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Adewumi LaundryHouse <no-reply@localhost>")

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.console.EmailBackend",
    },
}
