"""The list of the bookings, and those of one customer (docs/rules/bookings.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest

from apps.bookings import selectors
from apps.bookings.models import Status
from apps.bookings.selectors import (
    booking_list,
    booking_page,
    bookings_of_customer,
    how_many_bookings,
    shown_status,
)
from apps.bookings.services import Edit, call_again, put_together
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory
from apps.stock.services import edit_item

pytestmark = pytest.mark.django_db


@pytest.fixture
def dish(office):
    return office.item(500, name="Dish", rent=Decimal("180.50"))


def listed(office, now=NOW, **asked):
    return booking_list(*office.place, now=now, **asked)


def shown(months):
    """The bookings of these months, in their order."""
    return [row.booking for month in months for row in month.rows]


def chips(found):
    return {chip.key: chip.count for chip in found.chips}


@pytest.fixture
def one_of_each(office, dish):
    """A booking in each status, by its status, each for an event on another day."""
    made = {
        Status.ESTIMATE: office.make({dish: 1}, day=25),
        Status.BOOKED: office.booked({dish: 1}, day=24),
        Status.OUT: office.booked({dish: 1}, day=23),
        Status.BACK: office.booked({dish: 1}, day=22),
        Status.BILLED: office.booked({dish: 1}, day=21),
        Status.CANCELLED: office.booked({dish: 1}, day=20),
    }
    for status in (Status.OUT, Status.BACK, Status.BILLED):
        move_to(made[status], status, NOW)
    made[Status.CANCELLED], _now = office.cancel(made[Status.CANCELLED])
    return made


# What a page calls a booking


@pytest.mark.parametrize(
    ("status", "now", "word", "tone"),
    [
        (Status.ESTIMATE, NOW, "Estimate", "brand"),
        (Status.ESTIMATE, at(25, 23), "Estimate", "brand"),
        (Status.ESTIMATE, at(26), "Date passed", ""),
        (Status.BOOKED, at(23, 23), "Booked", ""),
        (Status.BOOKED, at(24), "Not marked Out", "danger"),
        (Status.OUT, at(24, 23), "Out", ""),
        (Status.OUT, at(25), "Not back yet", "danger"),
        (Status.BACK, at(30), "Bill to make", "warning"),
        (Status.BILLED, at(30), "Billed", ""),
        (Status.CANCELLED, at(30), "Cancelled", ""),
    ],
)
def test_book_2_what_is_late_or_has_passed_is_worked_out(one_of_each, status, now, word, tone):
    said = shown_status(one_of_each[status], now, with_money=True)

    assert (said.word, said.tone) == (word, tone)


def test_role_18_that_a_bill_is_to_make_is_said_only_with_money(one_of_each):
    assert shown_status(one_of_each[Status.BACK], NOW, with_money=False).word == "Back"


# The list and its chips


def test_the_nearest_event_stands_first_by_month(office, dish):
    later, first, same_day = (office.make({dish: 1}, day=day) for day in (33, 20, 20))

    months = listed(office).months

    assert [month.first for month in months] == [on(1), on(32)]
    assert shown(months) == [first, same_day, later]


def test_each_chip_shows_its_own_and_says_how_many(office, one_of_each):
    counts = {"open": 4} | dict.fromkeys(Status.values, 1)

    assert chips(listed(office)) == counts
    for status, booking in one_of_each.items():
        found = listed(office, show=status)
        assert (found.picked.key, shown(found.months)) == (status, [booking])
    # The open ones are those with something still to do, and what is no chip shows them too.
    for show in ("", "open", "no such chip"):
        found = listed(office, show=show)
        assert {row.status for row in shown(found.months)} == {
            Status.ESTIMATE,
            Status.BOOKED,
            Status.OUT,
            Status.BACK,
        }


@pytest.mark.parametrize("status", [Status.BILLED, Status.CANCELLED])
def test_what_is_over_shows_the_newest_first(office, dish, status):
    bookings = [office.booked({dish: 1}, day=day) for day in (20, 33, 21)]
    for booking in bookings:
        office.cancel(booking) if status == Status.CANCELLED else move_to(booking, status, NOW)

    assert shown(listed(office, show=status).months) == [bookings[1], bookings[2], bookings[0]]


@pytest.fixture
def parts_of_3(monkeypatch):
    monkeypatch.setattr(selectors, "PART", 3)


def test_book_26_what_is_over_comes_in_parts_of_whole_months(office, dish, parts_of_3):
    # One in December, three in January, one in February and one in March.
    days = (20, 33, 34, 35, 65, 95)
    december, *january, february, march = (office.booked({dish: 1}, day=day) for day in days)
    for booking in (december, *january, february, march):
        office.cancel(booking)

    first = listed(office, show=Status.CANCELLED)

    # The third newest is in January, so all of January shows.
    assert shown(first.months) == [march, february, *january[::-1]]
    assert (first.over.left, first.over.shown_from) == (1, january[0].first_day)
    assert (first.over.next_month, first.over.next_until) == (on(1), on(1))
    # The chip still counts every one.
    assert chips(first)[Status.CANCELLED] == 6
    rest = listed(office, show=Status.CANCELLED, until=first.over.next_until)
    assert shown(rest.months) == [march, february, *january[::-1], december]
    assert (rest.over.left, rest.over.next_until) == (0, None)
    # A month that is shown already asks for nothing more, and hides nothing.
    assert shown(listed(office, show=Status.CANCELLED, until=on(95)).months) == shown(first.months)


def test_book_26_everything_that_waits_for_work_is_shown_and_only_old_estimates_come_in_parts(
    office, dish, parts_of_3
):
    old = [office.make({dish: 1}, day=day) for day in (13, 14, 15, 33, 34, 35)]
    coming = [office.make({dish: 1}, day=day) for day in range(50, 55)]
    then = at(40)

    assert shown(listed(office, now=then).months) == coming
    found = listed(office, now=then, show=Status.ESTIMATE)
    assert shown(found.months) == [*coming, *old[:2:-1]]
    assert found.over.left == 3
    found = listed(office, now=then, show=Status.ESTIMATE, until=found.over.next_until)
    assert shown(found.months) == [*coming, *old[::-1]]


@pytest.mark.parametrize("status", [Status.BOOKED, Status.OUT, Status.BACK])
def test_book_26_work_that_waits_never_stands_behind_the_button(office, dish, parts_of_3, status):
    """A load that is late, or a final bill that nobody made for months: all of them show."""
    waiting = [office.booked({dish: 1}, day=day) for day in (15, 16, 33, 34, 65)]
    for booking in waiting:
        if status != Status.BOOKED:
            move_to(booking, status, NOW)
    then = at(130)

    for chip in ("", status):
        found = listed(office, now=then, show=chip)
        assert (shown(found.months), found.over.left) == (waiting, 0)


def test_book_26_a_search_looks_through_all_of_them(office, dish, parts_of_3):
    for day in range(40, 50):
        office.cancel(office.booked({dish: 1}, day=day))
    old = office.booked({dish: 1}, day=20, event="Nikah")
    office.cancel(old)

    found = listed(office, show=Status.CANCELLED, search="nikah")

    assert (shown(found.months), found.over.left) == ([old], 0)


def test_follow_5_an_estimate_whose_date_has_passed_leaves_the_open_ones(office, dish):
    old, older = office.make({dish: 1}, day=15), office.make({dish: 1}, day=14)
    coming = office.make({dish: 1}, day=20)
    then = at(16, 9)

    still_open = listed(office, now=then)
    estimates = listed(office, now=then, show=Status.ESTIMATE)

    assert shown(still_open.months) == [coming]
    assert still_open.waiting == 1
    # It stays under Estimates, after those that can still be booked.
    assert shown(estimates.months) == [coming, old, older]
    assert [month.date_passed for month in estimates.months] == [False, True]
    assert [row.status.word for row in estimates.months[1].rows] == ["Date passed"] * 2
    # On the day of the event it is not over yet.
    assert old in shown(listed(office, now=at(15, 23)).months)


def test_the_head_counts_the_whole_list_whatever_is_searched(office, one_of_each):
    found = listed(office, search="nobody", show=Status.BILLED)

    assert (found.booked, found.waiting, found.booking_count) == (1, 1, 6)
    assert (found.shown_count, found.found_elsewhere) == (0, 0)


# The search


@pytest.fixture
def pearl(office, dish):
    customer = CustomerFactory(
        business=office.business, name="Pearl Events", place="Hill Town", phone="+919000000001"
    )
    venue = VenueFactory(business=office.business, name="Riverside Hall", town="Lake Town")
    return office.make({dish: 1}, customer=customer, venue=venue, event="Nikah")


@pytest.mark.parametrize(
    "search",
    [
        "1001",
        "pearl",
        "HILL town",
        "nikah",
        "riverside, lake",
        "90000 00001",
        "+91-90000-00001",
        "pearl 1001 nikah",
    ],
)
def test_a_booking_is_found_by_its_number_customer_event_and_place(office, dish, pearl, search):
    # With no phone: a made-up one can hold the digits 1001 too, and is then rightly found.
    lotus = CustomerFactory(business=office.business, name="Lotus", phone="")
    office.make({dish: 1}, customer=lotus)

    found = listed(office, search=search)

    assert shown(found.months) == [pearl]
    assert (chips(found)["open"], chips(found)["booked"]) == (1, 0)


def test_an_estimate_with_no_venue_is_searched_too(office, dish):
    booking = office.make({dish: 1}, venue=None)

    assert shown(listed(office, search="1001").months) == [booking]


def test_a_search_with_nothing_under_the_chip_says_how_many_the_others_have(office, pearl):
    found = listed(office, search="pearl", show=Status.BOOKED)

    assert (found.months, found.found_elsewhere) == ([], 1)


# The calls


def test_follow_3_the_calls_that_are_due_stand_first_for_a_role_that_makes_them(office, dish):
    late, today, not_yet = (office.make({dish: 2}, day=day) for day in (19, 20, 30))
    call_again(*office.place, late.pk, uuid.uuid7(), office.person, call_on=on(13), now=NOW)
    call_again(
        *office.place,
        today.pk,
        uuid.uuid7(),
        office.person,
        call_on=on(14),
        said="Ask again",
        now=NOW,
    )
    call_again(*office.place, not_yet.pk, uuid.uuid7(), office.person, call_on=on(15), now=NOW)
    then = at(14, 9)

    calls = listed(office, now=then, with_calls=True).calls

    assert [(call.follow_up.booking, call.days_late, call.rent) for call in calls] == [
        (late, 1, Decimal("361.00")),
        (today, 0, Decimal("361.00")),
    ]
    assert calls[1].follow_up.last_said == "Ask again"
    # Not for another role, nor while something is looked for.
    assert listed(office, now=then).calls == []
    assert listed(office, now=then, with_calls=True, search="1001").calls == []
    assert listed(office, now=then, with_calls=True, show=Status.BOOKED).calls == []


# The sums


def test_a_row_shows_the_pieces_and_the_rent_of_the_bookings_own_page(office, dish):
    """PostgreSQL adds up the list, and Python the page. They must say the same."""
    tray = office.item(50, name="Tray", rent=Decimal("25.75"))
    borrowed = {"name": "Fountain", "lender": "Another", "pieces": 2, "rent": Decimal("1999.99")}
    booking = office.make({dish: 7, tray: 3}, borrowed={uuid.uuid7(): borrowed})
    other = office.make({dish: 1})
    # One taken off counts in neither (BOOK-18), and a later rent changes nothing (STOCK-13).
    office.change(booking, pieces={tray.pk: Edit(3, 0)})
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("999.00")})

    rows = {row.booking: row for month in listed(office).months for row in month.rows}

    for one in (booking, other):
        page = booking_page(*office.place, one.pk, now=NOW, with_money=True)
        assert (rows[one].pieces, rows[one].rent) == (page.pieces, page.money.rent)
    assert (rows[booking].pieces, rows[booking].rent) == (9, Decimal("5263.48"))


# Those of one customer


def test_cust_6_a_customers_page_shows_every_booking_newest_first(office, dish):
    theirs = CustomerFactory(business=office.business)
    first, last, cancelled = (
        office.make({dish: 1}, day=day, customer=theirs) for day in (20, 40, 25)
    )
    office.make({dish: 1})
    office.cancel(cancelled)

    months = bookings_of_customer(*office.place, theirs, now=NOW)

    assert shown(months) == [last, cancelled, first]


def test_cust_6_after_two_are_put_together_the_right_one_has_the_bookings_of_both(office, dish):
    right, wrong = (CustomerFactory(business=office.business) for _ in range(2))
    bookings = [office.make({dish: 1}, customer=one) for one in (right, wrong)]
    put_together(office.business, wrong.pk, right.pk, office.person)

    months = bookings_of_customer(*office.place, right, now=NOW)

    assert set(shown(months)) == set(bookings)


def test_cust_6_the_list_of_customers_counts_all_but_the_cancelled(office, one_of_each):
    other = CustomerFactory(business=office.business)

    counts = how_many_bookings(*office.place)

    assert (counts[office.customer.pk], counts[other.pk]) == (5, 0)


def test_another_business_or_branch_sees_none_of_them(office, one_of_each):
    for other in (Office(), Office(branch=BranchFactory(business=office.business))):
        assert listed(other).booking_count == 0
        assert not how_many_bookings(*other.place)
        assert bookings_of_customer(*other.place, office.customer, now=NOW) == []


def test_a_change_of_the_customer_moves_the_booking_to_the_new_one(office, dish):
    booking, other = office.make({dish: 1}), CustomerFactory(business=office.business)
    office.change(booking, changes={"customer": other})

    assert shown(bookings_of_customer(*office.place, other, now=NOW)) == [booking]
