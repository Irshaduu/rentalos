"""What the bookings show on an item's box and on the count of its pieces (docs/rules/stock.md,
STOCK-9 and STOCK-10; docs/rules/availability.md). Stock itself never reads a booking, so what it
does with real ones is tested here. It is Saturday 12 December 2026, 10 in the morning."""

import re
import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import BookingLine, Status
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to
from apps.core.tests.page_reader import words
from apps.stock.models import Why
from apps.stock.selectors import look_at_count
from apps.stock.services import LeavesShort, change_count
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def dish(office):
    return office.item(100, name="Chafing dish, steel")


@pytest.fixture
def take_out(office, dish):
    def take(pieces, *, warned=False):
        return change_count(
            *office.place,
            uuid.uuid7(),
            office.person,
            item=dish,
            pieces=pieces,
            why=Why.LOST,
            note="",
            warned=warned,
        )

    return take


@pytest.fixture
def look(office, dish):
    return lambda pieces: look_at_count(*office.place, dish, pieces=pieces, taking=True, now=NOW)


@pytest.fixture
def holders(client, office, dish):
    """Who has the pieces, as the item's box says it on a day: the address and the words of each
    row, and whether its badge is red."""

    def on_day(day=12, role=Role.OFFICE_STAFF):
        member = MembershipFactory(branch=office.branch, role=role)
        client.force_login(member.user)
        html = client.get(reverse("stock:item", args=[dish.pk]), {"day": on(day).isoformat()}).text
        if 'id="held-title"' not in html:
            return []
        section = html[html.index('id="held-title"') : html.index('id="days-title"')]
        rows = re.findall(r'<a class="list__row" href="([^"]+)">(.*?)</a>', section, re.S)
        return [
            (
                address,
                words(row),
                "badge--danger" in row,
            )
            for address, row in rows
        ]

    return on_day


def page_of(booking):
    return reverse("bookings:booking", args=[booking.pk])


def test_the_box_names_each_booking_that_has_the_pieces_with_the_way_to_it(office, dish, holders):
    booked = office.booked({dish: 30}, day=13)
    out = office.out({dish: 40}, at(11, 9), at(14, 11))
    later = office.booked({dish: 5}, day=20)

    name = office.customer.name
    assert holders() == [
        (page_of(out), f"{name} Booking {out.number} Fri 11 Dec to Mon 14 Dec 40 Out", False),
        (
            page_of(booked),
            f"{name} Booking {booked.number} Sat 12 Dec to Mon 14 Dec 30 Booked",
            False,
        ),
    ]
    assert [address for address, *_ in holders(20)] == [page_of(later)]
    assert holders(24) == []


@pytest.mark.parametrize("role", Role)
def test_every_role_sees_who_has_the_pieces(office, dish, holders, role):
    booking = office.booked({dish: 30}, day=13)

    assert [address for address, *_ in holders(role=role)] == [page_of(booking)]


def test_avail_4_a_late_load_says_so_in_red_with_the_day_it_was_due(office, dish, holders):
    not_back = office.out({dish: 40}, at(5, 9), at(8, 11))
    not_marked = office.trip({dish: 10}, at(6, 9), at(9, 11), now=at(1))

    # Also weeks from now: they hold their pieces with no end.
    for day in (12, 30):
        assert [(address, row.split(" Dec ")[-2:], red) for address, row, red in holders(day)] == [
            (page_of(not_back), ["to Tue 8", "40 Not back yet"], True),
            (page_of(not_marked), ["to Wed 9", "10 Not marked Out"], True),
        ]


def test_avail_9_pieces_that_wait_for_a_second_trip_have_a_row_of_their_own(office, dish, holders):
    on_time = office.out({dish: 40}, at(11, 9), at(14, 11))
    late = office.out({dish: 10}, at(5, 9), at(8, 11))
    # Added after each load left.
    for booking, more in ((on_time, 5), (late, 3)):
        lines = BookingLine.objects.for_business(office.business).for_branch(office.branch)
        lines.filter(booking=booking).update(pieces=F("pieces") + more)

    # A booking that is Out was marked, so its late rows never say Not marked Out.
    assert [(address, row.rsplit(" Dec ", 1)[1]) for address, row, _red in holders()] == [
        (page_of(late), "10 Not back yet"),
        (page_of(on_time), "40 Out"),
        (page_of(late), "3 Not back yet"),
        (page_of(on_time), "5 Booked"),
    ]


def test_avail_4_a_load_due_back_earlier_today_is_no_problem_yet(office, dish, holders):
    office.out({dish: 40}, at(10, 9), at(12, 9))

    ((_address, row, red),) = holders()

    # The day it is due, and not the midnight its hold ends at.
    assert row.endswith("Thu 10 Dec to Sat 12 Dec 40 Out")
    assert not red
    assert holders(13) == []


def test_avail_19_what_a_load_due_back_earlier_today_brings_is_said_in_plain_words(
    client, signed_in, office, dish
):
    """As Availability says it. In red only what is short without that load."""
    signed_in()

    def where_the_pieces_are():
        html = client.get(reverse("stock:item", args=[dish.pk])).text
        start = html.index('id="where-title"')
        part = html[start : html.index("</section>", start)]
        return words(part), "notice--danger" in part

    office.trip({dish: 68}, at(12, 14), at(13, 11), now=at(9, 9))
    office.out({dish: 40}, at(10, 9), at(12, 9))
    said, is_red = where_the_pieces_are()
    assert "Available 0 none left" in said
    assert said.endswith("Waits for 8, due back earlier today.")
    assert not is_red

    taken = office.trip({dish: 35}, at(12, 15), at(13, 11), booked=False)
    move_to(taken, Status.BOOKED, NOW)
    said, is_red = where_the_pieces_are()
    assert "3 short. Bookings hold more pieces than you own on this day." in said
    assert said.endswith("Waits for 40, due back earlier today.")
    assert is_red


def test_avail_3_an_estimate_and_a_cancelled_booking_have_no_pieces(office, dish, holders):
    office.make({dish: 5}, day=13)
    office.cancel(office.booked({dish: 30}, day=13))

    assert holders() == []


# ---------------------------------------------------------------------------
# Taking pieces out of the stock


def test_stock_9_the_pieces_in_the_godown_are_the_owned_ones_less_those_that_are_out(
    office, dish, look, take_out
):
    office.out({dish: 40}, at(11, 9), at(14, 11))
    # Booked pieces stand in the godown until they leave, also while their loading time passes.
    office.trip({dish: 30}, at(12, 9), at(14, 11), now=at(11))

    assert look(1).standing.in_godown == 60
    assert not look(60).too_many
    assert look(61).too_many
    with pytest.raises(ValidationError, match="60"):
        take_out(61, warned=True)
    take_out(60, warned=True)
    assert office.owned([dish]) == [40]


def test_stock_9_a_late_load_is_not_in_the_godown(office, dish, look):
    office.out({dish: 40}, at(5, 9), at(8, 11))

    assert look(1).standing.in_godown == 60


def test_stock_10_the_first_day_a_booking_is_left_short_is_named_and_the_booking_stays(
    office, dish, look, take_out
):
    office.booked({dish: 60}, day=25)
    first = office.booked({dish: 90}, day=20)

    assert look(10).short is None
    # The load leaves the day before its event.
    assert (look(15).short.date, look(15).short.pieces) == (on(19), 5)
    with pytest.raises(LeavesShort):
        take_out(15)
    assert office.owned([dish]) == [100]
    take_out(15, warned=True)

    assert office.owned([dish]) == [85]
    assert office.lines(first) == {"Chafing dish, steel": 90}
    assert office.short(first) == {"Chafing dish, steel": 5}


def test_stock_10_an_estimate_is_never_left_short(office, dish, look):
    office.make({dish: 90}, day=20)

    assert look(100).short is None


def test_stock_7_and_10_a_repeat_is_never_warned_about_what_it_took_itself(office, dish):
    office.booked({dish: 60}, day=20)
    key = uuid.uuid7()

    def take(warned):
        boxes = {"item": dish, "pieces": 50, "why": Why.LOST, "warned": warned}
        return change_count(*office.place, key, office.person, **boxes)

    _change, first = take(warned=True)
    # The same tap sent again, from the page before its warning.
    _change, again = take(warned=False)

    assert (first, again, office.owned([dish])) == (True, False, [50])
