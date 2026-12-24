"""What the site refuses before it looks at who asks, and the pages for it (config/refusals.py)."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile, TemporaryUploadedFile
from django.core.handlers.wsgi import WSGIRequest
from django.test import Client, RequestFactory

from apps.users.tests.factories import MembershipFactory
from config.refusals import MAX_SEND_BYTES, MAX_THROWN_AWAY, SendLimitMiddleware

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
