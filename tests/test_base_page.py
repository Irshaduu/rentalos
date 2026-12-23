"""The page base: the page every other page builds on, the icon tag, and the state
pages (docs/DESIGN.md, Screen states)."""

import re

import pytest
from django.contrib.auth.decorators import login_not_required
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import HttpResponse
from django.template import engines
from django.test import Client
from django.urls import path
from django.views.decorators.http import require_POST

PAGE = '{% extends "base.html" %}{% block title %}A page{% endblock %}'


def render_page(request):
    return HttpResponse(engines["django"].from_string(PAGE).render({}, request))


# The pages below are public: they only test the page base and the state pages, and
# show nothing private.


@login_not_required
def plain_page(request):
    return render_page(request)


@login_not_required
def refused(request):
    raise PermissionDenied("A reason for the code, never for the person.")


@login_not_required
def unreadable(request):
    raise SuspiciousOperation("This request is unreadable on purpose.")


@login_not_required
def broken(request):
    raise RuntimeError("This page breaks on purpose.")


@login_not_required
@require_POST
def saves(request):
    return HttpResponse("Saved.")


urlpatterns = [
    path("page/", plain_page),
    path("refused/", refused),
    path("unreadable/", unreadable),
    path("broken/", broken),
    path("saves/", saves),
]

pytestmark = pytest.mark.urls(__name__)


def test_every_page_loads_the_design_system_the_font_and_the_busy_button(client):
    html = client.get("/page/").content.decode()

    for file in (
        "css/tokens.css",
        "css/base.css",
        "css/components.css",
        "fonts/anek-malayalam/latin.woff2",
        "js/busy.js",
    ):
        assert f"/static/{file}" in html
    assert "<title>A page | RentalOS</title>" in html


def test_a_page_holds_what_it_says_when_a_send_did_not_go(client):
    # With no internet nothing more can be asked for, so the words wait on the page, hidden.
    html = client.get("/page/").content.decode()
    notice = html[html.index('id="not-sent"') :]

    assert "hidden" in notice.split(">")[0]
    assert 'data-silent="No internet, or it is too slow.' in notice
    # A page outside the app saves nothing.
    assert "Not saved" not in notice


def test_every_file_the_base_page_names_exists(client):
    html = client.get("/page/").content.decode()
    files = re.findall(r'"/static/([^"#]+)', html)

    assert files
    assert [file for file in files if finders.find(file) is None] == []


def test_a_page_says_it_is_indian_english(client):
    # A screen reader on a phone picks its voice from this.
    assert '<html lang="en-in">' in client.get("/page/").content.decode()


def test_an_unknown_address_shows_our_page_not_found(client):
    response = client.get("/no-such-page/")

    assert response.status_code == 404
    assert "Page not found" in response.content.decode()


def test_a_refused_page_says_it_is_for_other_roles_and_never_shows_the_reason(client):
    response = client.get("/refused/")

    assert response.status_code == 403
    html = response.content.decode()
    assert "Not open to your role" in html
    assert "A reason for the code" not in html


def test_a_form_open_too_long_says_nothing_was_saved():
    client = Client(enforce_csrf_checks=True)

    response = client.post("/saves/")

    assert response.status_code == 403
    html = response.content.decode()
    assert "This page was open too long" in html
    assert "Nothing was saved." in html


def test_a_request_that_cannot_be_read_shows_our_page(client):
    response = client.get("/unreadable/")

    assert response.status_code == 400
    assert "This request could not be read" in response.content.decode()


def test_a_server_failure_shows_our_page_and_says_nothing_was_saved():
    client = Client(raise_request_exception=False)

    response = client.get("/broken/")

    assert response.status_code == 500
    assert "Nothing was saved." in response.content.decode()


def test_the_icon_tag_writes_one_icon_from_the_sprite_for_the_eye_only():
    html = engines["django"].from_string('{% load icons %}{% icon "house" %}').render({})

    assert html == (
        '<svg class="icon" aria-hidden="true">'
        '<use href="/static/icons/icons.svg#house"></use></svg>'
    )


def test_every_icon_a_template_or_the_lab_asks_for_is_in_the_sprite(settings):
    base = settings.BASE_DIR
    sprite = (base / "static" / "icons" / "icons.svg").read_text(encoding="utf-8")
    in_sprite = set(re.findall(r'<symbol id="([a-z0-9-]+)"', sprite))
    asked = {}
    pages = [*base.glob("templates/**/*.html"), *base.glob("apps/*/templates/**/*.html")]
    for page in pages:
        for name in re.findall(r"""{% icon ["']([^"']+)["'] %}""", page.read_text("utf-8")):
            asked.setdefault(name, page.name)
    for page in base.glob("design/lab/**/*.html"):
        for name in re.findall(r'icons\.svg#([^"]+)"', page.read_text("utf-8")):
            asked.setdefault(name, page.name)

    assert asked
    assert {name: page for name, page in asked.items() if name not in in_sprite} == {}
