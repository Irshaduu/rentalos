"""Safe defaults from the first app: sign-in, a strict CSP, signed-in pages never kept by the
browser, one language, a small admin, and the files from outside as they were checked."""

import hashlib

import pytest
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.urls import path
from test_permissions import PAGES

from apps.users.decorators import kept_by_the_browser, page
from apps.users.tests.factories import MembershipFactory


@page(every_member=True)
def plain_page(request):
    return HttpResponse("A page nobody marked public.")


# Public: it only tests that a visitor's page is left alone, and shows nothing private.
@login_not_required
def public_page(request):
    return HttpResponse("A page marked public.")


@page(every_member=True)
@kept_by_the_browser
def kept_picture(request):
    return HttpResponse("A picture.", status=int(request.GET.get("status", 200)))


urlpatterns = [
    path("plain/", plain_page),
    path("public/", public_page),
    path("kept/", kept_picture),
]

#: The only pages a signed-in person's browser may keep, and why (ADR-0022).
KEPT_PAGES = {
    "stock:small_photo": "a picture of a dish, nothing private; a new photo has a new address",
    "stock:big_photo": "the same photo, bigger",
}

#: The only models in the Django admin, and why. The admin is for emergencies.
#: A business record is never in it: it changes only through its service, so
#: every rule runs (CONTRIBUTING.md, Code rules).
ADMIN_MODELS = {
    "users.User": "set up or turn off a user",
    "auth.Group": "Django's own, for the admin's staff permissions",
}

#: Files from outside the repo, kept exactly as they were checked. A new version
#: changes its line here in the same commit, so a file changed by anything else
#: fails. The font: Anek Malayalam, English letters, as Google Fonts served it
#: (ADR-0017). htmx 4.0.2, its licence beside it, as npm's own checksum matched it (ADR-0011):
#: never 4.0.1, whose swaps broke in Chrome.
FILES_FROM_OUTSIDE = {
    "static/fonts/anek-malayalam/latin.woff2": (
        "c85ad831a67708182cd61eb83d50ae1a0f519c09eac9f93be4aaada5e50bd5d2"
    ),
    "static/fonts/bill-sans/regular.woff2": (
        "cde651ec7db0f3bbdd606871afac91c289c8435be0418f3ac23e6daf36bc5886"
    ),
    "static/fonts/bill-sans/bold.woff2": (
        "33117fbb0997333f229ab2433db6f70692850718191e3dfcec6d953d534df9f1"
    ),
    "static/vendor/htmx/htmx.min.js": (
        "fd25ba3fe5e44768756f23862a6daa4f928192199a121e825e882e719bc8aabd"
    ),
}


def test_a_page_needs_sign_in_unless_it_is_marked_public(client, settings):
    settings.ROOT_URLCONF = __name__

    response = client.get("/plain/")

    assert response.status_code == 302
    assert response.url.startswith(settings.LOGIN_URL)


def test_a_page_marked_public_opens_for_a_visitor(client, settings):
    settings.ROOT_URLCONF = __name__

    assert client.get("/public/").status_code == 200


def test_every_answer_carries_a_strict_content_security_policy(client, settings):
    settings.ROOT_URLCONF = __name__

    policy = client.get("/plain/")["Content-Security-Policy"]

    assert "script-src 'self'" in policy
    assert "style-src 'self'" in policy
    assert "object-src 'none'" in policy
    assert "unsafe-inline" not in policy
    assert "unsafe-eval" not in policy


@pytest.mark.django_db
def test_a_page_shown_to_a_signed_in_person_is_never_kept_by_the_browser(client, settings):
    settings.ROOT_URLCONF = __name__
    client.force_login(MembershipFactory().user)

    response = client.get("/plain/")

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]


def test_only_the_photos_of_items_may_be_kept_by_the_browser():
    marked = {
        name for name, found in PAGES.items() if hasattr(found.callback, "kept_by_the_browser")
    }

    assert marked == KEPT_PAGES.keys()


@pytest.mark.django_db
def test_stock_18_a_page_that_may_be_kept_is_kept_for_a_year_by_this_browser_only(client, settings):
    settings.ROOT_URLCONF = __name__
    client.force_login(MembershipFactory().user)

    answer = client.get("/kept/")

    parts = set(answer["Cache-Control"].split(", "))
    assert parts == {"private", "max-age=31536000", "immutable"}
    # Or a new cookie would make the browser ask for every photo again.
    assert "Vary" not in answer
    # Or the browser would keep the key of this person's session for a year, beside the photo.
    assert not answer.cookies


@pytest.mark.django_db
@pytest.mark.parametrize("status", [403, 404, 500])
def test_what_such_a_page_refuses_is_never_kept(client, settings, status):
    settings.ROOT_URLCONF = __name__
    client.force_login(MembershipFactory().user)

    assert "no-store" in client.get("/kept/", {"status": status})["Cache-Control"]


def test_a_page_for_a_visitor_is_left_to_the_browser(client, settings):
    settings.ROOT_URLCONF = __name__

    assert "no-store" not in client.get("/public/").get("Cache-Control", "")


def test_english_is_the_only_language_until_a_second_is_wanted(settings):
    assert [code for code, _name in settings.LANGUAGES] == ["en"]
    assert settings.LOCALE_PATHS == [settings.BASE_DIR / "locale"]


def test_business_records_are_never_in_the_admin():
    assert {model._meta.label for model in admin.site._registry} == ADMIN_MODELS.keys()


@pytest.mark.parametrize(("file", "checksum"), FILES_FROM_OUTSIDE.items())
def test_every_file_from_outside_is_the_one_checked(settings, file, checksum):
    assert hashlib.sha256((settings.BASE_DIR / file).read_bytes()).hexdigest() == checksum
