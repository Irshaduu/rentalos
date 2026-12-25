"""The settings of a server (config/settings/production.py, ADR-0026), and how it writes its log.

The image itself, with gunicorn and a real PDF, is tried in CI (tests/image/try_image.py)."""

import logging
import os
import re
import subprocess
import sys
from importlib import import_module, reload
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.test import override_settings
from sample_paper import SAMPLE, sample_context

from apps.core.pdf import ORIGIN, static_file
from apps.core.tests.paper_reader import pages_of
from apps.users.models import BusinessDetails
from config import urls
from config.logs import NoCustomerData

ROOT = Path(__file__).resolve().parent.parent

#: What render.yaml gives a server, made up.
MADE_UP = {
    "ALLOWED_HOSTS": "rentals.example, rentalos.onrender.example",
    "DJANGO_SECRET_KEY": "only-for-tests-" * 4,
    "DB_NAME": "made_up",
    "DB_USER": "made_up",
    "DB_PASSWORD": "made-up",
}

HASHED = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


@pytest.fixture
def server(monkeypatch):
    """Reads the settings of a server again, with other values where a test gives them."""

    def read(**others):
        monkeypatch.setattr(os, "environ", os.environ | MADE_UP | others)
        return reload(import_module("config.settings.production"))

    monkeypatch.setattr(os, "environ", os.environ | MADE_UP)
    # Reading them changes what Python does with an error that nobody caught.
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    return read


# ---------------------------------------------------------------------------
# The settings


def command_on_a_server(*command):
    return subprocess.run(  # noqa: S603
        [sys.executable, "manage.py", *command],
        cwd=ROOT,
        env=os.environ | MADE_UP | {"DJANGO_SETTINGS_MODULE": "config.settings.production"},
        capture_output=True,
        text=True,
    )


def test_django_finds_nothing_to_say_about_a_server():
    done = command_on_a_server("check", "--deploy", "--fail-level", "WARNING")

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("name", ["ALLOWED_HOSTS", "DJANGO_SECRET_KEY", "DB_PASSWORD"])
def test_a_server_does_not_start_without_what_it_needs(server, name):
    if name == "ALLOWED_HOSTS":
        with pytest.raises(ImproperlyConfigured, match=name):
            server(**{name: ""})
    else:
        os.environ[name] = ""
        with pytest.raises(ImproperlyConfigured, match=name):
            reload(import_module("config.settings.base"))


def test_a_server_says_which_one_it_is_with_no_place_for_errors_too(server):
    """The command demo asks for it, and SENTRY_DSN can still be empty on the first day."""
    assert server(SENTRY_ENVIRONMENT="staging", SENTRY_DSN="").SENTRY_ENVIRONMENT == "staging"
    assert server(SENTRY_ENVIRONMENT="", SENTRY_DSN="").SENTRY_ENVIRONMENT == ""


def test_a_wrong_value_of_the_database_ends_with_the_word_the_runbook_explains():
    """The log never says more (config/logs.py), and this is met in the middle of a restore."""
    done = command_on_a_server("migrate", "--noinput")

    assert done.returncode == 1
    assert done.stderr.splitlines()[-1].startswith("django.db.utils.OperationalError")
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    assert "`OperationalError`: one of the five values is wrong" in runbook


def test_the_site_comes_back_by_itself_when_its_database_was_restarted(server):
    """A connection is kept for the next page, because a new one takes time, and it is tried before
    it is used. Without that, every kept one gives an error page after a restart of the database.
    The image is tried for it too (tests/image/try_image.py)."""
    database = server().DATABASES["default"]

    assert database["CONN_HEALTH_CHECKS"] is True
    assert 0 < database["CONN_MAX_AGE"] <= 600


def test_a_server_answers_only_to_its_own_names(server):
    assert server().ALLOWED_HOSTS == ["rentals.example", "rentalos.onrender.example"]


def test_an_old_secret_key_counts_for_a_while(server):
    assert server().SECRET_KEY_FALLBACKS == []
    assert server(DJANGO_SECRET_KEY_FALLBACKS="the-old-one").SECRET_KEY_FALLBACKS == ["the-old-one"]


@pytest.fixture
def as_on_a_server(server, settings):
    """The site with the settings that decide how it answers a request."""
    production = server()
    for name in ("SECURE_PROXY_SSL_HEADER", "SECURE_SSL_REDIRECT", "SECURE_REDIRECT_EXEMPT"):
        setattr(settings, name, getattr(production, name))


@pytest.mark.django_db
@pytest.mark.usefixtures("as_on_a_server")
def test_only_the_health_check_answers_over_plain_http(client):
    # A redirect would count as healthy, and nobody would ask the database.
    assert client.get("/health/").json() == {"status": "ok"}
    assert client.get("/sign-in/").status_code == 301
    # What the host's proxy says of a person who came over https.
    assert client.get("/sign-in/", headers={"X-Forwarded-Proto": "https"}).status_code == 200


# ---------------------------------------------------------------------------
# The admin


def test_sign_35_the_admin_is_off_on_a_server_until_a_setting_turns_it_on(server):
    assert server().ADMIN_IS_ON is False
    assert server(DJANGO_ADMIN="on").ADMIN_IS_ON is True


@pytest.mark.parametrize("is_on", [True, False])
def test_sign_35_the_admin_has_an_address_only_while_it_is_on(settings, is_on):
    settings.ADMIN_IS_ON = is_on
    try:
        addresses = [str(one.pattern) for one in reload(urls).urlpatterns]
    finally:
        settings.ADMIN_IS_ON = True
        reload(urls)

    assert ("admin/" in addresses) is is_on


# ---------------------------------------------------------------------------
# The static files


@pytest.fixture(scope="module")
def collected_once(tmp_path_factory):
    """Collecting takes seconds, so these tests share one folder. Its storage is the server's, as
    test_a_server_gives_each_static_file_a_hash holds."""
    changes = {"STORAGES": HASHED, "STATIC_ROOT": tmp_path_factory.mktemp("static") / "files"}
    with override_settings(**changes):
        call_command("collectstatic", interactive=False, verbosity=0)
    return changes


@pytest.fixture
def collected(collected_once, settings):
    """The static files as a server has them, each with a hash in its name."""
    settings.STORAGES = collected_once["STORAGES"]
    settings.STATIC_ROOT = collected_once["STATIC_ROOT"]
    return settings.STATIC_ROOT


def test_a_server_gives_each_static_file_a_hash(server):
    production = server()

    assert production.STORAGES == HASHED
    # Right after Django's own, so a static file never goes through the rest.
    assert production.MIDDLEWARE[:2] == [
        "django.middleware.security.SecurityMiddleware",
        "whitenoise.middleware.WhiteNoiseMiddleware",
    ]
    assert len(production.MIDDLEWARE) == len(import_module("config.settings.base").MIDDLEWARE) + 1


def test_every_static_file_a_template_names_is_there(collected):
    """On a server a name with no file stops the whole page, and on the laptop nobody sees it."""
    html = "".join(
        template.read_text(encoding="utf-8")
        for folder in ("templates", "apps")
        for template in (ROOT / folder).rglob("*.html")
    )
    names = set(re.findall(r"{% static '([^']+)'", html))

    assert len(names) == len(set(re.findall(r"{% static [^%]+%}", html)))
    for name in names:
        assert re.search(r"\.[0-9a-f]{12}\.\w+$", static(name)), name


def test_no_module_asks_for_another_by_its_plain_name(collected):
    """Django puts the hash in what a stylesheet names, and not in what a module imports. The
    browser would then load that module twice: by its plain name, and by the one the page gives."""
    ours = [path for path in collected.rglob("*.js") if "admin" not in path.parts]
    plain = r"""(?:\bfrom|\bimport)\s*\(?\s*["'][./][^"']*["']"""

    assert ours
    assert [path.name for path in ours if re.search(plain, path.read_text(encoding="utf-8"))] == []


@pytest.mark.usefixtures("sample_paper")
def test_a_paper_finds_its_styles_and_fonts_under_their_hashed_names(collected):
    context = sample_context(BusinessDetails(name="Sample Rentals"))
    html = render_to_string("paper.html", {**context, "paper": SAMPLE})

    assert re.search(r'href="/static/css/paper\.[0-9a-f]{12}\.css"', html)
    assert {font.family for font in pages_of(SAMPLE, context).fonts.values()} == {"Bill Sans"}


def test_paper_9_a_paper_reads_nothing_outside_the_collected_files(collected):
    (collected.parent / "secret.css").write_text("", encoding="utf-8")

    assert static_file(f"{ORIGIN}{static('css/paper.css')}").parent == collected / "css"
    for name in ("../secret.css", "css/none.css", "css", "staticfiles.json"):
        assert static_file(f"{ORIGIN}/static/{name}") is None


# ---------------------------------------------------------------------------
# The log


def written(error):
    record = logging.LogRecord(
        "django.request", logging.ERROR, "", 1, "Internal Server Error: %s", ("/customers/",), None
    )
    record.exc_info = (type(error), error, error.__traceback__)
    return NoCustomerData().format(record)


def test_the_log_says_where_it_broke_and_never_whose_data_it_was():
    def save():
        raise IntegrityError("DETAIL: Key (phone)=(+919000000001) already exists.")

    try:
        try:
            save()
        except IntegrityError as error:
            raise ValueError("Anjali has this number") from error
    except ValueError as error:
        log = written(error)

    assert "ERROR django.request: Internal Server Error: /customers/" in log
    assert "in save" in log
    assert log.index("django.db.utils.IntegrityError") < log.index("builtins.ValueError")
    # The two messages. The line of code that made each one is in the log, and holds no data.
    code = "".join(line for line in log.splitlines() if not line.startswith("    "))
    assert "9000000001" not in code
    assert "Anjali" not in code


def test_an_error_that_comes_from_itself_has_an_end():
    try:
        error = ValueError("once")
        raise error from error
    except ValueError as raised:
        assert written(raised).count("builtins.ValueError") == 1


def test_a_command_that_fails_says_where_and_never_whose_data_it_was():
    """The host keeps what migrate prints before each release, and it runs on the real data."""
    fails = (
        "from django.db import IntegrityError\n"
        "def save(): raise IntegrityError('Key (phone)=(+919000000001) is duplicated.')\n"
        "save()"
    )
    done = command_on_a_server("shell", "--verbosity", "0", "--command", fails)

    assert done.returncode == 1
    assert "in save" in done.stderr
    assert "django.db.utils.IntegrityError" in done.stderr
    assert "9000000001" not in done.stdout + done.stderr


def test_a_command_still_says_what_it_was_given_wrong():
    refuses = (
        "from django.core.management.base import CommandError\n"
        "raise CommandError('Row 3 has no name.')"
    )
    done = command_on_a_server("shell", "--verbosity", "0", "--command", refuses)

    assert done.returncode == 1
    assert "Row 3 has no name." in done.stderr
