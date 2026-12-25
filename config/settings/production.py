"""Settings for a server that people use: staging and the real one (ADR-0026).

Every value that differs between servers, and every secret, comes from an environment variable.
render.yaml names them all. The image sets these settings itself (Dockerfile).
"""

import sys

from config.env import env
from config.errors import start_telling
from config.logs import write_uncaught

from .base import *  # noqa: F403
from .base import BASE_DIR, DATABASES, MIDDLEWARE

# Exact names only, with a comma between two: never * or a whole host's names.
ALLOWED_HOSTS = [name.strip() for name in env("ALLOWED_HOSTS").split(",")]

# On the day the secret key changes, the old one stays here for a while. Without it every person
# would be signed out, and need a new code (ADR-0019).
SECRET_KEY_FALLBACKS = env("DJANGO_SECRET_KEY_FALLBACKS", default="").split()

# The admin's page is not there, so nobody can try the developer's password on it. "on" opens it
# for an emergency (SIGN-35).
ADMIN_IS_ON = env("DJANGO_ADMIN", default="off") == "on"

# The host's proxy ends https and passes plain http on, with this header. Trusted only because the
# proxy stands in front: never on a server that the internet reaches by itself.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
# The host asks the health check over http, and takes a redirect for a healthy answer. Then nobody
# would ever ask the database.
SECURE_REDIRECT_EXEMPT = [r"^health/$"]

# The header in which that proxy says where a request came from, for the limit on sign-in tries of
# each internet address (SIGN-21). Only one that the proxy writes itself, whatever a visitor sends:
# never X-Forwarded-For, whose first part a visitor writes. Empty until that is proved
# (docs/RUNBOOK.md).
CLIENT_IP_HEADER = env("CLIENT_IP_HEADER", default="")

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# For how long a browser refuses plain http, in seconds. An hour in the first week, then a day, then
# a year (31536000), once https has worked all the time: a browser cannot be told to forget it.
SECURE_HSTS_SECONDS = 3600
SILENCED_SYSTEM_CHECKS = [
    "security.W005",  # HSTS for every subdomain too: another one may be used for something else.
    "security.W021",  # HSTS in the browsers' own list: very hard to undo.
]

# A connection stays open for the next request. One the database has closed meanwhile is made again.
DATABASES = {
    "default": DATABASES["default"] | {"CONN_MAX_AGE": 60, "CONN_HEALTH_CHECKS": True},
}

# The app serves its own static files (ADR-0026). A file's name carries a hash of what is in it, so
# a browser keeps it for good, and a new version has a new name.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *(name for name in MIDDLEWARE if name != "django.middleware.security.SecurityMiddleware"),
]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# The Owner's sign-in codes (ADR-0019). With no mail service set, a code does not go out, and the
# page says so. A slow one is left after 10 seconds, or a few of them would stop the whole site.
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": env("SMTP_HOST", default="not-set.invalid"),
            "port": 587,
            "use_tls": True,
            "username": env("SMTP_USERNAME", default=""),
            "password": env("SMTP_PASSWORD", default=""),
            "timeout": 10,
        },
    },
}
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="not-set@localhost")

# Everything goes to the host's log. Django's own two ways are taken off: with DEBUG off, one says
# nothing, and the other mails the errors to nobody.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"no_data": {"()": "config.logs.NoCustomerData"}},
    "handlers": {"log": {"class": "logging.StreamHandler", "formatter": "no_data"}},
    "root": {"handlers": ["log"], "level": "WARNING"},
    "loggers": {
        "django": {"handlers": [], "level": "WARNING"},
        # With every paper it names the styles for a screen that it leaves out.
        "weasyprint": {"level": "ERROR"},
    },
}

# Where errors are told (ADR-0027), and under which name, so that nobody takes staging for the real
# one. With no address nothing starts, and nothing is sent. The name is read without one too: the
# command demo fills only a server that says it is staging.
SENTRY_DSN = env("SENTRY_DSN", default="")
SENTRY_ENVIRONMENT = env("SENTRY_ENVIRONMENT", default=None if SENTRY_DSN else "")

# A command that fails, like migrate before a release, does not go through the log above. This comes
# after every setting, so one that is missing still says its name.
sys.excepthook = write_uncaught

if SENTRY_DSN:
    # The host says by itself which commit runs.
    start_telling(SENTRY_DSN, SENTRY_ENVIRONMENT, env("RENDER_GIT_COMMIT", default="") or None)
