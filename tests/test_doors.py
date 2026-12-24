"""Every link and every form of every page, for each role: none leads to a page that is shut to that
role (ROLE-8), or to no page at all. What a role may open is typed by hand in
tests/test_permissions.py."""

from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest
from django.test import Client
from django.urls import Resolver404, resolve
from test_permissions import (
    ACCOUNTANT,
    FILES,
    GODOWN,
    MATRIX,
    OFFICE,
    OWNER,
    address_of,
    address_with,
)

from apps.bookings.models import Booking
from apps.users.models import Role
from apps.users.selectors import may_open
from apps.users.tests.factories import MembershipFactory


class Doors(HTMLParser):
    """Every address of this site that a page names, whatever for: a link, a form, a picture, or a
    part that a script asks for."""

    def __init__(self, html):
        super().__init__()
        self.found = set()
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.found |= {
            value
            for _name, value in attrs
            if value and value.startswith("/") and not value.startswith("/static/")
        }


def problem_with(user, door):
    """What is wrong with this door for this person, or None."""
    try:
        view = resolve(urlsplit(door).path).func
    except Resolver404:
        return "no page"
    is_public = not getattr(view, "login_required", True)
    return None if is_public or may_open(user, view) else "shut"


def test_a_door_that_is_shut_or_leads_nowhere_is_caught(db):
    office = MembershipFactory(role=Role.OFFICE_STAFF).user
    page = '<a href="/users/">x</a><form action="/nowhere/"></form><i data-part="/stock/?q=a"></i>'

    found = {door: problem_with(office, door) for door in Doors(page).found}

    assert found == {"/users/": "shut", "/nowhere/": "no page", "/stock/?q=a": None}


@pytest.mark.django_db
@pytest.mark.parametrize("role", [OWNER, ACCOUNTANT, OFFICE, GODOWN])
def test_role_8_no_page_shows_a_role_a_door_that_is_shut_to_it(role):
    member = MembershipFactory(role=Role(role))
    client = Client()
    client.force_login(member.user)
    # One business with every kind of record, so the lists and the calendars are full too.
    addresses = {name: address_of(name, member.business) for name in MATRIX if name not in FILES}
    addresses = {name: at for name, at in addresses.items() if MATRIX[name][role] == 200}
    # And each booking, whatever has become of it.
    for booking in Booking.objects.for_business(member.business):
        name = f"a booking that is {booking.get_status_display()}, {booking.number}"
        addresses[name] = address_with("bookings:booking", booking.pk)

    seen, problems = set(), {}
    for name, address in addresses.items():
        answer = client.get(address)
        assert answer.status_code == 200, name
        doors = Doors(answer.text).found
        seen |= doors
        for door in doors:
            if problem := problem_with(member.user, door):
                problems[name, door] = problem

    assert seen
    assert problems == {}
