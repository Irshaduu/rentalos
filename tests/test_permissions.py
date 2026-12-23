"""The permission matrix: every page, for every kind of visitor (ADR-0020, ROLE-11).

It finds every page by itself, from the project's own list of addresses, so a new page
with no row fails here. Each answer is typed by hand, never read from the permission
lists: this test is the second opinion on them.
"""

from urllib.parse import urlsplit

import pytest
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.urls import URLPattern, URLResolver, get_resolver, include, path, reverse

from apps.users.decorators import page
from apps.users.models import Role
from apps.users.roles import PERMISSIONS
from apps.users.services import turn_off
from apps.users.tests.factories import DeveloperFactory, MembershipFactory

#: Addresses that are not pages of the app, and why.
NOT_PAGES = {
    "admin": "the Django admin: only for the developer, with its own checks",
    "health": "the host's health check: public, and it shows nothing",
}

SIGNED_OUT, TURNED_OFF = "signed out", "turned off"
OWNER, ACCOUNTANT, OFFICE, GODOWN = "owner", "accountant", "office_staff", "godown_manager"
DEVELOPER, SUPERUSER = "developer", "superuser"

VISITORS = [SIGNED_OUT, OWNER, ACCOUNTANT, OFFICE, GODOWN, TURNED_OFF, DEVELOPER, SUPERUSER]

#: Where a visitor who is not signed in is sent.
SIGN_IN = "/sign-in/"


def row(*, owner, accountant, office, godown):
    """A page's answer for each visitor: a status code, or the address it sends them to.
    Nobody outside a business ever gets in: a visitor and a person who is turned off go
    to the sign-in page, and the developer is refused, a superuser too."""
    return {
        SIGNED_OUT: SIGN_IN,
        OWNER: owner,
        ACCOUNTANT: accountant,
        OFFICE: office,
        GODOWN: godown,
        TURNED_OFF: SIGN_IN,
        DEVELOPER: 403,
        SUPERUSER: 403,
    }


#: Each page's row, by its address name, like "users:list". Typed by hand. A public page
#: writes its whole row, without row().
MATRIX: dict[str, dict] = {}


def found_pages(resolver, prefix=""):
    """Every page under these addresses, by name, with its view."""
    found = {}
    for item in resolver.url_patterns:
        if isinstance(item, URLResolver):
            if item.namespace not in NOT_PAGES:
                inside = f"{prefix}{item.namespace}:" if item.namespace else prefix
                found |= found_pages(item, inside)
        elif isinstance(item, URLPattern):
            assert item.name, f"Give every page a name: {item.pattern} has none."
            if item.name not in NOT_PAGES:
                found[f"{prefix}{item.name}"] = item.callback
    return found


def mark_problem(view):
    """What is wrong with a page's mark, or None when it is right."""
    if not getattr(view, "login_required", True):
        return None
    mark = getattr(view, "page_mark", None)
    if mark is None:
        return "it has no @page mark"
    if not mark.every_member and mark.permission not in PERMISSIONS:
        return f"no app lists the permission {mark.permission!r}"
    return None


def sign_in_as(client, visitor):
    """Signs this browser in as this kind of visitor."""
    if visitor == SIGNED_OUT:
        return
    if visitor in (DEVELOPER, SUPERUSER):
        client.force_login(DeveloperFactory(is_superuser=visitor == SUPERUSER))
        return
    if visitor == TURNED_OFF:
        # As in life: they were signed in, then an Owner turned them off.
        owner = MembershipFactory(owner=True)
        person = MembershipFactory(business=owner.business)
        client.force_login(person.user)
        turn_off(owner.business, person.pk, by=owner.user)
        return
    client.force_login(MembershipFactory(role=Role(visitor)).user)


def answer_of(client, name):
    """What the page answers: its status code, or the address it sends the visitor to."""
    response = client.get(reverse(name))
    return urlsplit(response.url).path if response.status_code == 302 else response.status_code


PAGES = found_pages(get_resolver())


def test_role_11_every_page_has_a_row_and_every_row_a_page():
    assert MATRIX.keys() == PAGES.keys()


def test_every_row_answers_every_visitor():
    assert {name: set(VISITORS) - row.keys() for name, row in MATRIX.items()} == dict.fromkeys(
        MATRIX, set()
    )


def test_every_page_carries_a_mark_with_a_known_permission():
    problems = {name: mark_problem(view) for name, view in PAGES.items()}

    assert {name: problem for name, problem in problems.items() if problem} == {}


# Skipped until the first page is built: there is nothing to ask yet.
@pytest.mark.django_db
@pytest.mark.parametrize("visitor", VISITORS)
@pytest.mark.parametrize("name", sorted(PAGES))
def test_role_11_each_visitor_gets_in_or_is_refused(client, name, visitor):
    sign_in_as(client, visitor)

    assert answer_of(client, name) == MATRIX[name][visitor]


# ---------------------------------------------------------------------------
# The matrix itself is tested on planted pages.


@page(every_member=True)
def everyones_page(request):
    return HttpResponse("ok")


@page("users.manage_users")
def owners_page(request):
    return HttpResponse("ok")


@page("users.no_such_permission")
def wrongly_marked_page(request):
    return HttpResponse("ok")


def unmarked_page(request):
    return HttpResponse("ok")


# Public: only the test above asks it.
@login_not_required
def public_page(request):
    return HttpResponse("ok")


planted = [
    path("everyone/", everyones_page, name="everyone"),
    path("owners/", owners_page, name="owners"),
    path("wrong/", wrongly_marked_page, name="wrong"),
    path("unmarked/", unmarked_page, name="unmarked"),
    path("public/", public_page, name="public"),
]
urlpatterns = [
    path("planted/", include((planted, "planted"))),
    path("health/", unmarked_page, name="health"),
]

NO_ROLE = row(owner=403, accountant=403, office=403, godown=403)
PLANTED_MATRIX = {
    "planted:everyone": row(owner=200, accountant=200, office=200, godown=200),
    "planted:owners": row(owner=200, accountant=403, office=403, godown=403),
    "planted:wrong": NO_ROLE,
    "planted:unmarked": NO_ROLE,
    "planted:public": dict.fromkeys(VISITORS, 200),
}


def test_the_walk_finds_every_page_and_names_the_ones_with_a_wrong_mark():
    pages = found_pages(get_resolver(__name__))

    assert pages.keys() == PLANTED_MATRIX.keys()
    assert {name for name, view in pages.items() if mark_problem(view)} == {
        "planted:wrong",
        "planted:unmarked",
    }


@pytest.mark.django_db
@pytest.mark.urls(__name__)
@pytest.mark.parametrize("visitor", VISITORS)
def test_the_matrix_tells_every_kind_of_visitor_apart(client, visitor):
    sign_in_as(client, visitor)

    answers = {name: answer_of(client, name) for name in PLANTED_MATRIX}

    assert answers == {name: answers_of[visitor] for name, answers_of in PLANTED_MATRIX.items()}
