"""The page base: the page every other page builds on, the icon tag, and the state
pages (docs/DESIGN.md, Screen states)."""

import re

import pytest
from django.contrib.auth.decorators import login_not_required
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import HttpResponse
from django.template import engines
from django.template.loader import render_to_string
from django.test import Client
from django.urls import path
from django.views.decorators.http import require_POST
from PIL import Image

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


def test_every_page_has_the_apps_mark_for_the_tab_and_for_a_phones_home_screen(client, settings):
    html = client.get("/page/").content.decode()
    icons = settings.BASE_DIR / "static" / "icons"

    named = re.findall(r'<link rel="(?:apple-touch-)?icon" href="/static/icons/([^"]+)"', html)
    assert named == ["mark.ico", "mark.svg", "mark-180.png"]
    # Without this the Home Screen shows the page's own name, cut short.
    assert '<meta name="apple-mobile-web-app-title" content="RentalOS">' in html
    with Image.open(icons / "mark.ico") as tab, Image.open(icons / "mark-180.png") as phone:
        assert tab.size == (32, 32)
        # A phone cuts the corners itself, and shows a clear part in black.
        assert (phone.size, phone.mode) == ((180, 180), "RGB")


def test_the_apps_mark_has_the_shapes_of_the_sprite_and_the_colours_of_the_tokens(settings):
    # A picture in the browser's tab reads neither of them, so the drawing repeats both.
    static = settings.BASE_DIR / "static"
    mark = (static / "icons" / "mark.svg").read_text(encoding="utf-8")
    sprite = (static / "icons" / "icons.svg").read_text(encoding="utf-8")
    tokens = (static / "css" / "tokens.css").read_text(encoding="utf-8")
    dish = re.search(r'<symbol id="chafing-dish".*?</symbol>', sprite, re.DOTALL)
    shapes = re.findall(r"<(?:path|circle|rect) [^>]+>", dish.group())
    gold = re.search(r"--color-gold: light-dark\((#[0-9a-f]{6}),", tokens)
    ink = re.search(r"--color-on-gold: (#[0-9a-f]{6});", tokens)

    assert shapes
    assert [shape for shape in shapes if shape not in mark] == []
    assert f'fill="{gold.group(1)}"' in mark
    assert f'stroke="{ink.group(1)}"' in mark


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


def test_a_server_failure_shows_our_page_and_never_says_what_nobody_can_know():
    client = Client(raise_request_exception=False)

    response = client.get("/broken/")

    assert response.status_code == 500
    # It may have failed after a save (docs/DESIGN.md, Weak signal).
    assert "look first if it was saved" in response.text
    assert "Nothing was saved" not in response.text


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


def test_every_style_is_used_by_a_page(settings):
    """A style that only the lab shows would go to every phone for nothing."""
    base = settings.BASE_DIR
    where = [
        *base.glob("apps/**/*.*"),
        *base.glob("templates/**/*.*"),
        *base.glob("static/js/*.js"),
    ]
    pages = "\n".join(
        one.read_text("utf-8")
        for one in where
        if one.suffix in (".html", ".js", ".py") and "tests" not in one.parts
    )

    # The names that stand in a class, without the template's own words between them.
    classes = re.findall(
        r"""(?:class=|"class": |classList\.\w+\(|className = )"((?:{%.*?%}|{{.*?}}|[^"])*)\"""",
        pages,
    )
    in_a_class = set(re.sub(r"{%.*?%}|{{.*?}}", " ", " ".join(classes)).split())

    def is_used(name):
        # A plain word, like info, also stands where it is no style: an icon, a message.
        if re.fullmatch(r"[a-zA-Z0-9]+", name):
            return name in in_a_class
        # A template can put the end of a name together: badge--{{ status.tone }}.
        block, _, end = name.rpartition("--")
        put_together = end and re.search(rf"(?<![\w-]){re.escape(block)}--{{", pages)
        # htmx puts its own names on a page.
        return (
            name.startswith("htmx-")
            or put_together
            or re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", pages)
        )

    unused = {}
    for sheet in [*base.glob("static/css/*.css"), *base.glob("apps/*/static/**/*.css")]:
        rules = re.sub(r"/\*.*?\*/|url\(.*?\)", "", sheet.read_text("utf-8"), flags=re.S)
        for name in set(re.findall(r"\.([a-zA-Z][\w-]*)", rules)):
            if not is_used(name):
                unused[name] = sheet.name
    assert unused == {}


def test_what_loses_typed_words_is_red_on_the_card_that_asks_first():
    card = render_to_string("components/leave_card.html")

    buttons = re.findall(r'<button class="([^"]+)"[^>]*>([^<]+)</button>', card)
    assert buttons == [("btn", "Stay here"), ("btn btn--danger", "Leave")]
