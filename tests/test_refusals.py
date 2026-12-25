"""What the site refuses before it looks at who asks, and the pages for it (config/refusals.py)."""

import contextlib
import io
import re
import socket
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from runpy import run_path
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Event, Thread
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

import pytest
from django.conf import settings as project
from django.core.files.uploadedfile import SimpleUploadedFile, TemporaryUploadedFile
from django.core.handlers.wsgi import WSGIRequest
from django.test import Client, RequestFactory

from apps.users.tests.factories import MembershipFactory
from config import refusals
from config.refusals import MAX_SEND_BYTES, MAX_THROWN_AWAY, SendLimitMiddleware
from config.wsgi import application

pytestmark = pytest.mark.django_db

FORM = "application/x-www-form-urlencoded"
#: An address for each way a request goes: a public page, one that needs sign-in, one that takes no
#: form, and one that no page has.
ADDRESSES = ["/sign-in/", "/stock/", "/health/", "/nowhere/"]
#: One that takes a photo. Its key is a fixed one, so the test has one name in every process.
NEW_ITEM = "/stock/new/01999999-0000-7000-8000-000000000000/"


@pytest.fixture
def written(monkeypatch):
    """The files that were written to the server's disk."""
    files = []
    make = TemporaryUploadedFile.__init__

    def watched(self, name, *args, **kwargs):
        files.append(name)
        make(self, name, *args, **kwargs)

    monkeypatch.setattr(TemporaryUploadedFile, "__init__", watched)
    return files


def a_stranger():
    """A browser that nobody signed in, whose safety code (CSRF) is right: anyone can make one."""
    client = Client(enforce_csrf_checks=True)
    client.cookies["csrftoken"] = "a" * 32
    return client


def sends_a_file(client, address, size):
    file = SimpleUploadedFile("photo.jpg", b"x" * size)
    return client.post(address, {"csrfmiddlewaretoken": "a" * 32, "photo": file})


@pytest.mark.parametrize("address", [*ADDRESSES, NEW_ITEM])
def test_a_send_that_is_too_big_is_refused_before_anything_is_written(written, address):
    response = sends_a_file(a_stranger(), address, MAX_SEND_BYTES)

    assert response.status_code == 413
    assert "This is too big to send" in response.text
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert written == []


def test_stock_17_a_photo_a_little_over_its_limit_still_gets_the_words_beside_its_box(client):
    client.force_login(MembershipFactory(owner=True).user)

    response = sends_a_file(client, NEW_ITEM, 11 * 1024 * 1024)

    assert response.status_code == 422
    assert "This photo is over 10 MB. Choose a smaller copy of it." in response.text


@pytest.mark.parametrize(
    ("size", "is_read"), [(MAX_SEND_BYTES + 1, True), (MAX_THROWN_AWAY + 1, False)]
)
def test_only_a_send_that_a_person_may_have_made_is_read_to_its_end(size, is_read):
    """gunicorn closes the connection on one that is not, and the person sees no page."""
    sent = io.BytesIO(b"x" * size)
    environ = RequestFactory().post("/sign-in/").environ
    environ |= {"wsgi.input": sent, "CONTENT_LENGTH": str(size)}

    answer = SendLimitMiddleware(None)(WSGIRequest(environ))

    assert answer.status_code == 413
    assert sent.tell() == (size if is_read else 0)


def test_a_slow_sender_of_something_too_big_is_not_heard_out(monkeypatch):
    """gunicorn waits for ever, so a few of them, with a letter now and then, stopped the site."""
    monkeypatch.setattr(refusals, "SECONDS_TO_THROW_AWAY", 0.3)
    ours, theirs = socket.socketpair()
    environ = RequestFactory().post("/sign-in/").environ | {
        "wsgi.input": ours.makefile("rb"),
        "gunicorn.socket": ours,
        "CONTENT_LENGTH": str(MAX_SEND_BYTES + 1),
    }
    is_answered = Event()

    def send_slowly():
        # It gives up after 10 seconds, so a wait without an end fails here and does not hang.
        ends = time.monotonic() + 10
        try:
            while time.monotonic() < ends and not is_answered.wait(0.05):
                theirs.sendall(b"x")
        except OSError:
            pass
        theirs.close()

    sender = Thread(target=send_slowly)
    began = time.monotonic()
    sender.start()
    answer = SendLimitMiddleware(None)(WSGIRequest(environ))
    took = time.monotonic() - began
    is_answered.set()
    sender.join()
    ours.close()

    assert answer.status_code == 413
    assert took < 5


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("cut", "status"), [(0, "422"), (2, "403")])
def test_a_form_that_was_cut_on_its_way_counts_for_nothing(cut, status):
    """A phone that loses its signal in the middle. The server then only says that no more comes,
    and half an amount would be saved as the whole one. It goes through the server's own door, which
    closes the test's connection to the database, because the client of a test never cuts a form."""
    body = f"csrfmiddlewaretoken={'a' * 32}&who=BCDF-GHJK".encode()
    sent = RequestFactory().post("/sign-in/", body, content_type=FORM, secure=True).environ
    sent |= {
        "wsgi.input": io.BytesIO(body[: len(body) - cut]),
        "HTTP_ORIGIN": "https://testserver",
        "HTTP_COOKIE": f"csrftoken={'a' * 32}",
    }
    answered = []

    page = b"".join(application(sent, lambda status, headers: answered.append(status)))

    assert answered[0].startswith(status)
    # Read whole it is a wrong code, and stands in its box again.
    assert (b"BCDF-GH" in page) == (cut == 0)


# ---------------------------------------------------------------------------
# The try on staging (tests/image/try_slow_senders.py)


@pytest.fixture
def slow_senders():
    return run_path(str(project.BASE_DIR / "tests/image/try_slow_senders.py"))


@contextlib.contextmanager
def serving(server):
    """Runs this server beside the test. Gives its address."""
    with server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.django_db(transaction=True)
def test_the_try_says_good_where_nobody_waits(slow_senders, live_server, settings, capsys):
    settings.ALLOWED_HOSTS = ["127.0.0.1"]

    slow_senders["main"](live_server.url.replace("localhost", "127.0.0.1"), seconds=0.1)

    assert "Good: the site answered all the time" in capsys.readouterr().out


def test_the_try_fails_where_slow_senders_stop_the_site(slow_senders, monkeypatch):
    """A site with one thread, that reads each form to its end before it does anything else."""

    class OneAtATime(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))

        def log_message(self, *args):
            pass

    monkeypatch.setitem(slow_senders["main"].__globals__, "PATIENCE", 1)
    with serving(HTTPServer(("127.0.0.1", 0), OneAtATime)) as site:
        with pytest.raises(SystemExit, match="The site stopped"):
            slow_senders["main"](site, seconds=0.1)


@pytest.mark.django_db(transaction=True)
def test_the_try_fails_where_the_host_holds_only_the_first_part(
    slow_senders, settings, monkeypatch
):
    """Our own app with one thread, behind a host that holds the first 1 MB of a send to look at it,
    and then hands the rest on as it comes. A short form is held whole there."""
    settings.ALLOWED_HOSTS = ["127.0.0.1"]
    monkeypatch.setitem(slow_senders["main"].__globals__, "PATIENCE", 1)

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    class HoldsTheFirstPart(StreamRequestHandler):
        def handle(self):
            head = b"".join(iter(self.rfile.readline, b"\r\n"))
            named = re.search(rb"(?i)content-length: (\d+)", head)
            length = int(named[1]) if named else 0
            held = self.rfile.read(min(length, 1024 * 1024))
            with contextlib.suppress(OSError), socket.create_connection(app.server_address) as on:
                on.sendall(head + b"\r\n" + held)
                is_coming = len(held) < length
                take = self.rfile.read1 if is_coming else on.makefile("rb").read1
                give = on.sendall if is_coming else self.wfile.write
                while piece := take():
                    give(piece)

    class Host(ThreadingTCPServer):
        daemon_threads = True

    app = WSGIServer(("127.0.0.1", 0), Quiet)
    app.set_app(application)
    with serving(app), serving(Host(("127.0.0.1", 0), HoldsTheFirstPart)) as site:
        with pytest.raises(SystemExit, match="The site stopped"):
            slow_senders["main"](site, seconds=0.1)


def test_the_try_has_more_senders_than_the_app_has_threads(slow_senders):
    """Or it would say good of any host."""
    ours = (project.BASE_DIR / "gunicorn.conf.py").read_text(encoding="utf-8")
    threads = int(re.search(r"^threads = (\d+)$", ours, re.MULTILINE)[1])

    assert slow_senders["SENDERS"] > threads
    # A longer one is refused before the app waits for it.
    assert slow_senders["LENGTH"] < MAX_SEND_BYTES


@pytest.mark.parametrize("length", [None, "", "x"])
def test_a_send_that_does_not_say_how_long_it_is_counts_as_empty(length):
    """So nobody goes round the limit by leaving the length out."""
    environ = RequestFactory().post("/sign-in/").environ | {"wsgi.input": io.BytesIO(b"who=x")}
    environ.pop("CONTENT_LENGTH", None)
    if length is not None:
        environ["CONTENT_LENGTH"] = length

    assert WSGIRequest(environ).body == b""


#: Forms that no page of ours sends, and that Django cannot read.
ODD_FORMS = {
    "other letters": (f"{FORM}; charset=utf-16", "who=x"),
    "too long": (FORM, "a=" + "x" * 3_000_000),
    "too many boxes": (FORM, "&".join(f"a{n}=1" for n in range(1100))),
    "no parts": ("multipart/form-data", "x"),
}


@pytest.mark.parametrize("address", ADDRESSES)
@pytest.mark.parametrize(("kind", "body"), ODD_FORMS.values(), ids=ODD_FORMS)
def test_a_form_that_cannot_be_read_gets_a_page_of_ours(address, kind, body):
    """The client of a test raises what no page catches. Some of these got past every page: Django's
    own views for 400, 404 and 500 read the form a second time."""
    response = a_stranger().generic("POST", address, body.encode(), content_type=kind)

    code = 404 if address == "/nowhere/" else 400
    assert response.status_code == code
    assert f"Code {code}" in response.text


@pytest.mark.parametrize(("kind", "body"), ODD_FORMS.values(), ids=ODD_FORMS)
def test_a_server_error_has_our_page_also_beside_a_form_that_cannot_be_read(
    monkeypatch, kind, body
):
    """Django's own view for it reads the form again, and then the answer is about the form."""

    def breaks(self, request):
        raise RuntimeError

    monkeypatch.setattr(SendLimitMiddleware, "__call__", breaks)
    visitor = a_stranger()
    visitor.raise_request_exception = False

    response = visitor.generic("POST", "/sign-in/", body.encode(), content_type=kind)

    assert response.status_code == 500
    assert "Code 500" in response.text
