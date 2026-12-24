"""What a server tells Sentry when something breaks (config/errors.py, ADR-0027): where, and never
whose data it was. Nothing here leaves the machine: each report is caught just before it would."""

import gzip
import json
import logging
import os
import subprocess
import sys
import threading
import urllib.parse
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import brotli
import pytest
import sentry_sdk
from django.core.signals import request_finished, request_started
from django.core.wsgi import get_wsgi_application
from django.db import IntegrityError, OperationalError, close_old_connections, connection
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import path
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from sentry_sdk.transport import Transport
from test_production import MADE_UP

from apps.users.decorators import page
from apps.users.tests.factories import MembershipFactory
from config.errors import TIMES_A_DAY, start_telling

ROOT = Path(__file__).resolve().parent.parent

#: Everything a report must never hold. It stands far from the code that fails, because the lines
#: around a failure are told, and they are ours.
PLANTED = {
    "name": "Plantedcustomer",
    "phone": "9000000001",
    "amount": "48271.50",
    "code": "BCDFGHJK",
    "searched": "Plantedsearch",
    "cookie": "Plantedcookie",
    "email": "planted@example.com",
    "person": "Plantedperson",
}


# ---------------------------------------------------------------------------
# Three ways to break, each full of a customer's data


@csrf_exempt
@page(every_member=True)
def save_customer(request, name):
    typed = request.POST.dict()
    phone, amount, code = typed["phone"], typed["amount"], typed["code"]
    try:
        raise IntegrityError(f"Key (phone)=({phone}) already exists.")
    except IntegrityError as error:
        raise ValueError(f"{typed['name']} owes {amount}, code {code}") from error


@csrf_exempt
@page(every_member=True)
def write_to_the_log(request, name):
    logger = logging.getLogger("apps.made_up")
    logger.error("%s could not be saved", request.POST["name"], extra={"typed": request.POST})
    logger.error(f"No customer has {request.POST['phone']}")
    try:
        raise ValueError(request.POST["amount"])
    except ValueError:
        logger.exception("Not saved for %s", request.POST["name"])
    return HttpResponse("Said in the log only.")


urlpatterns = [
    path("save/<str:name>/", save_customer),
    path("log/<str:name>/", write_to_the_log),
]


# ---------------------------------------------------------------------------
# What would be sent


class Kept(Transport):
    """In the place of the one that sends."""

    def __init__(self):
        super().__init__({"dsn": "https://key@errors.invalid/1"})
        self.sent = []

    def capture_envelope(self, envelope):
        self.sent.append(envelope.serialize().decode())


@pytest.fixture
def sent(monkeypatch):
    """Every report, whole, as it would go out."""
    kept = Kept()
    start = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **options: start(transport=kept, **options))
    # The library puts its own around it, once in each process.
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    yield kept.sent
    sentry_sdk.get_global_scope().set_client(None)


@pytest.fixture
def opens(client, settings):
    """Sends a form full of a customer's data to a page, as the server itself does."""
    settings.ROOT_URLCONF = __name__
    person = MembershipFactory(
        owner=True, user__email=PLANTED["email"], user__first_name=PLANTED["person"]
    )
    client.force_login(person.user)
    session = client.session.session_key
    answers = []

    def post(page):
        request = RequestFactory().post(
            f"/{page}/{PLANTED['name']}/?q={PLANTED['searched']}",
            {name: PLANTED[name] for name in ("name", "phone", "amount", "code")},
            headers={"X-Planted": PLANTED["cookie"], "User-Agent": PLANTED["cookie"]},
        )
        request.environ["HTTP_COOKIE"] = f"sessionid={session}; other={PLANTED['cookie']}"
        answer = get_wsgi_application()(
            request.environ, lambda status, headers, *_: answers.append(status)
        )
        answer.close()
        return answers[-1], session

    # A server closes old connections around each request. Here that is the test's own one, so it
    # stays open, as Django's own test client does it.
    signals = (request_started, request_finished)
    for signal in signals:
        signal.disconnect(close_old_connections)
    yield post
    for signal in signals:
        signal.connect(close_old_connections)


def reports(sent):
    """The events alone: each stands on the third line of what is sent."""
    return [json.loads(envelope.splitlines()[2]) for envelope in sent]


def hold_no_data(sent, *more):
    # What is sent in groups, like lines of a log, waits for this.
    sentry_sdk.flush()
    everything = urllib.parse.unquote("\n".join(sent))
    assert [word for word in (*PLANTED.values(), *more) if word in everything] == []


def functions(holder):
    return [frame["function"] for frame in holder["stacktrace"]["frames"]]


@pytest.mark.django_db
def test_a_page_that_breaks_tells_where_and_never_whose_data_it_was(sent, opens):
    start_telling("https://key@errors.invalid/1", "staging", "a1b2c3")

    status, session = opens("save")

    assert status.startswith("500")
    hold_no_data(sent, session)
    [report] = reports(sent)
    kinds = [error["type"] for error in report["exception"]["values"]]
    assert kinds[-2:] == ["IntegrityError", "ValueError"]
    assert functions(report["exception"]["values"][-1])[-1] == "save_customer"
    assert "raise ValueError(" in str(report["exception"]["values"][-1])
    assert report["transaction"] == "/save/{name}/"
    assert (report["environment"], report["release"]) == ("staging", "a1b2c3")


@pytest.mark.django_db
def test_a_line_in_the_log_is_told_with_none_of_its_words(sent, opens):
    start_telling("https://key@errors.invalid/1", "production")

    status, session = opens("log")

    assert status.startswith("200")
    hold_no_data(sent, session)
    plain, written_out, with_error = reports(sent)
    for report in (plain, written_out):
        assert report["logentry"] == {"message": "A line in the server's log, from apps.made_up"}
        assert "write_to_the_log" in functions(report["threads"]["values"][0])
    assert with_error["exception"]["values"][0]["type"] == "ValueError"


@pytest.mark.django_db
def test_the_library_alone_would_tell_all_of_it(sent, opens):
    """So the two tests above look for something that can be found."""
    sentry_sdk.init(dsn="https://key@errors.invalid/1")

    opens("save")

    everything = urllib.parse.unquote("\n".join(sent))
    assert {name for name, word in PLANTED.items() if word in everything} >= {
        *("name", "phone", "amount", "code", "searched", "email"),
    }


# ---------------------------------------------------------------------------
# What must never use up the month's reports


@pytest.mark.django_db
def test_the_same_error_is_told_a_few_times_a_day_and_never_hides_another(sent, opens, monkeypatch):
    start_telling("https://key@errors.invalid/1", "production")
    for _visit in range(TIMES_A_DAY + 2):
        opens("save")
    assert len(sent) == TIMES_A_DAY

    opens("log")
    assert len(sent) == TIMES_A_DAY + 3

    tomorrow = timezone.localdate() + timedelta(days=1)
    monkeypatch.setattr(timezone, "localdate", lambda: tomorrow)
    opens("save")
    assert len(sent) == TIMES_A_DAY + 4


@pytest.mark.django_db
def test_a_database_that_is_down_all_night_is_told_a_few_times(sent, client, monkeypatch):
    """The host asks for the health check every few seconds."""

    def database_down(*args, **kwargs):
        raise OperationalError("connection refused")

    start_telling("https://key@errors.invalid/1", "production")
    with monkeypatch.context() as night:
        night.setattr(connection, "cursor", database_down)
        answers = {client.get("/health/").status_code for _ask in range(20)}

    assert answers == {503}
    assert len(sent) == TIMES_A_DAY


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("query", "headers"),
    [
        ("", {"host": "another-site.example"}),
        ("?" + "&".join(f"q{number}=1" for number in range(1001)), {}),
    ],
    ids=["another host", "too many fields"],
)
def test_a_strange_request_is_refused_and_logged_and_not_told(sent, client, caplog, query, headers):
    """Any stranger can send thousands of these, and nothing of ours broke."""
    start_telling("https://key@errors.invalid/1", "production")

    assert client.get(f"/sign-in/{query}", headers=headers).status_code == 400

    assert any(line.name.startswith("django.security.") for line in caplog.records)
    assert sent == []


# ---------------------------------------------------------------------------
# On a server, with its own settings


@pytest.fixture
def sentry():
    """A made-up Sentry on this machine, with its address. It keeps what it is sent."""
    got = []

    class Keeper(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            unpack = {"gzip": gzip.decompress, "br": brotli.decompress}
            got.append(unpack[self.headers["Content-Encoding"]](body).decode())
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Keeper)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://key@127.0.0.1:{server.server_port}/1", got
    server.shutdown()
    server.server_close()


#: A command that fails, like a migration on the real data.
FAILS = (
    "from django.db import IntegrityError\n"
    "def save(): raise IntegrityError('Key (phone)=(+919000000001) is duplicated.')\n"
    "save()"
)


def on_a_server(*command, **settings):
    return subprocess.run(  # noqa: S603
        [sys.executable, "manage.py", *command],
        cwd=ROOT,
        env=os.environ
        | MADE_UP
        | {"DJANGO_SETTINGS_MODULE": "config.settings.production"}
        | settings,
        capture_output=True,
        text=True,
    )


def test_a_command_that_fails_is_told_and_logged_and_neither_holds_its_words(sentry):
    """The library puts its own sys.excepthook around ours, so both are tried together."""
    address, got = sentry
    done = on_a_server(
        *("shell", "--verbosity", "0", "--command", FAILS),
        SENTRY_DSN=address,
        SENTRY_ENVIRONMENT="staging",
    )

    assert done.returncode == 1
    [report] = reports(got)
    assert report["environment"] == "staging"
    assert report["exception"]["values"][-1]["type"] == "IntegrityError"
    assert "in save" in done.stderr
    assert "django.db.utils.IntegrityError" in done.stderr
    # What it was started with is not told either: that can name an Owner's email.
    for words in ("9000000001", "is duplicated"):
        assert words not in "".join(got) + done.stdout + done.stderr


def test_with_no_address_nothing_starts():
    asks = "import sentry_sdk; print(sentry_sdk.is_initialized())"
    done = on_a_server("shell", "--verbosity", "0", "--command", asks)

    assert done.stdout.strip() == "False", done.stderr


def test_a_server_that_tells_its_errors_has_a_name():
    done = on_a_server("check", SENTRY_DSN="https://key@errors.invalid/1", SENTRY_ENVIRONMENT="")

    assert done.returncode == 1
    assert "Set SENTRY_ENVIRONMENT" in done.stderr
