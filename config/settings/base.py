"""Settings shared by every environment.

Values that differ between machines come from environment variables
(see config/env.py and .env.example).
"""

from pathlib import Path

from django.utils.csp import CSP
from django.utils.translation import gettext_lazy as _

from config.env import env, load_env_file

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_env_file(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY")

DEBUG = False

ALLOWED_HOSTS: list[str] = []

# Whether the Django admin has its page. The developer's machine and the tests turn it on; a server
# only in an emergency (SIGN-35, ADR-0026).
ADMIN_IS_ON = False

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Our apps, each on its floor (docs/ARCHITECTURE.md).
    "apps.core",
    "apps.businesses",
    "apps.users",
    "apps.stock",
    "apps.customers",
    "apps.bookings",
    "apps.godown",
    "apps.bills",
    "apps.home",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    # Above everything that may read what was sent.
    "config.refusals.SendLimitMiddleware",
    # A signed-in page is never kept by the browser, so Back after signing out
    # shows nothing private. Above the sessions, because it has the last word on
    # what they say to the browser's cache.
    "apps.users.middleware.NoStoreMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every page needs sign-in, unless its view is marked @login_not_required.
    "apps.users.middleware.SignInRequiredMiddleware",
    # Then every page needs its mark, @page, and a person that mark lets in.
    "apps.users.middleware.BusinessMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Only our own server may send scripts, styles, pictures and fonts, and no
# inline script or style runs, so a script slipped into a page cannot run.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

AUTH_USER_MODEL = "users.User"

# The one way to sign in, and the one answer to what a person may do (ADR-0019, ADR-0020).
AUTHENTICATION_BACKENDS = ["apps.users.backends.SignInBackend"]

# A person stays signed in on a device until 30 days after their last visit there: each
# visit starts the 30 days again, and closing the browser ends nothing (SIGN-25).
# One that nobody has signed in with ends after a day (SIGN-41).
SESSION_ENGINE = "apps.users.sessions"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# The sign-in page, built with step 1 (docs/PLAN.md). An address, not a name,
# so it also works in a test with its own addresses.
LOGIN_URL = "/sign-in/"

# The header in which the host's proxy says where a request came from. With no name here, sign-in
# has no limit for each internet address (SIGN-21, config/settings/production.py).
CLIENT_IP_HEADER = ""

# What a server says it is, staging or production (config/settings/production.py).
SENTRY_ENVIRONMENT = ""

# Our models get a UUID7 key from apps/core/models.py (ADR-0008). This is
# only for the tables Django makes itself, like its many-to-many link tables.
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # The base layout, shared components and state pages; each app keeps
        # its own pages in its templates folder.
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# PostgreSQL 18 everywhere (ADR-0004).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME"),
        "USER": env("DB_USER"),
        "PASSWORD": env("DB_PASSWORD"),
        "HOST": env("DB_HOST", default="localhost"),
        "PORT": env("DB_PORT", default="5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"

# English only until a second language is wanted (ADR-0009).
LANGUAGES = [("en", _("English"))]

LOCALE_PATHS = [BASE_DIR / "locale"]

# Indian dates and numbers on every screen: Django has none of its own for
# English in India (docs/DESIGN.md, Numbers and dates).
FORMAT_MODULE_PATH = ["apps.core.formats"]

# India time for every date the system shows or stores as "today".
TIME_ZONE = "Asia/Kolkata"

USE_I18N = True

USE_TZ = True

STATIC_URL = "static/"

# The design system, the icons, the font and the shared JavaScript; each app
# keeps its own page files in its static folder (docs/ARCHITECTURE.md).
STATICFILES_DIRS = [BASE_DIR / "static"]

# Each machine sets its own mailer (local.py, test.py, production later).
# Here there is none, so a machine that forgets cannot send mail, nor print
# a sign-in or reset code into its logs.
MAILERS: dict[str, dict] = {}
