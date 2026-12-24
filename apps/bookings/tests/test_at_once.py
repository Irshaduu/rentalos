"""Two people at the same moment (docs/rules/availability.md, AVAIL-16; docs/rules/bookings.md).

Each call has its own thread and its own connection to PostgreSQL. Which one comes first is left to
chance, so most of these run a few times.
"""

import re
import threading
import uuid
from functools import partial

import pytest
from django.db import connection, transaction
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bookings.models import Booking, BookingCounter, Status
from apps.bookings.services import (
    Edit,
    PiecesShort,
    call_again,
    keep_sent_day,
    put_together,
    save_map_link,
)
from apps.bookings.tests.conftest import NOW, Office, at
from apps.bookings.tests.factories import VenueFactory
from apps.core.tests.at_once import at_once, wait_for_a_lock
from apps.customers.tests.factories import CustomerFactory
from apps.stock.models import Why
from apps.stock.services import LeavesShort, change_count

pytestmark = pytest.mark.django_db(transaction=True)

TIMES = 4

MAP = "https://maps.app.goo.gl/sample"


def split(answers):
    """The answers, and the errors, of calls that ran at once."""
    refused = [answer for answer in answers if isinstance(answer, Exception)]
    return [answer for answer in answers if answer not in refused], refused


def one_after_the_other(first, second):
    """Runs `second` while `first` has done its work and is not saved yet, so it must wait."""
    done = threading.Event()

    def slowly():
        with transaction.atomic():
            answer = first()
            done.set()
            wait_for_a_lock()
        return answer

    def meanwhile():
        done.wait(timeout=10)
        return second()

    return at_once(slowly, meanwhile)


# The pieces


def test_avail_16_two_estimates_booked_at_one_moment_never_take_the_same_pieces(office):
    for _ in range(TIMES):
        dish = office.item(10)
        estimates = [office.make({dish: 6}) for _ in range(2)]

        answers = at_once(*[partial(office.book, one) for one in estimates])

        (booked,), (refused,) = split(answers)
        assert isinstance(refused, PiecesShort)
        # The second one saw what the first one took.
        assert [one.look.short for one in refused.short] == [2]
        assert [office.saved(one).status for one in estimates].count(Status.BOOKED) == 1
        assert booked[0].status == Status.BOOKED


def test_avail_16_two_that_both_fit_are_both_booked(office):
    dish = office.item(10)
    estimates = [office.make({dish: 5}) for _ in range(2)]

    answers = at_once(*[partial(office.book, one) for one in estimates])

    assert split(answers)[1] == []
    assert {office.saved(one).status for one in estimates} == {Status.BOOKED}


def test_avail_16_a_yes_on_the_phone_and_a_saved_estimate_never_take_the_same_pieces(office):
    for _ in range(TIMES):
        dish = office.item(10)
        estimate = office.make({dish: 6})

        answers = at_once(partial(office.booked, {dish: 6}), partial(office.book, estimate))

        assert [type(error) for error in split(answers)[1]] == [PiecesShort]


def test_avail_16_a_booking_that_grows_and_a_new_one_never_take_the_same_pieces(office):
    for _ in range(TIMES):
        dish = office.item(10)
        booking, estimate = office.booked({dish: 4}), office.make({dish: 5})

        answers = at_once(
            partial(office.change, booking, pieces={dish.pk: Edit(4, 6)}),
            partial(office.book, estimate),
        )

        assert [type(error) for error in split(answers)[1]] == [PiecesShort]
        # One got its pieces, and the other stayed as it was.
        grew = office.lines(booking) == {dish.name: 6}
        assert grew != (office.saved(estimate).status == Status.BOOKED)


def test_avail_16_a_booking_and_pieces_taken_out_of_the_stock_meet_too(office):
    def take_out(item):
        return change_count(
            *office.place, uuid.uuid7(), office.person, item=item, pieces=5, why=Why.LOST
        )

    for _ in range(TIMES):
        dish = office.item(10)
        estimate = office.make({dish: 6})

        answers = at_once(partial(office.book, estimate), partial(take_out, dish))

        # Either the booking is refused, or the person who takes out is warned first (STOCK-10).
        ((error),) = split(answers)[1]
        assert isinstance(error, PiecesShort | LeavesShort)


def test_avail_16_the_same_items_in_another_order_never_stop_each_other(office):
    """Both lock their items by key, so neither waits for the other for good."""
    for _ in range(TIMES):
        items = [office.item(100) for _ in range(5)]
        estimates = [office.make({item: 1 for item in order}) for order in (items, reversed(items))]

        answers = at_once(*[partial(office.book, one) for one in estimates])

        assert split(answers)[1] == []


def test_avail_16_a_booking_that_waited_for_a_cancel_gets_its_pieces(office):
    dish = office.item(10)
    first, waits = office.booked({dish: 10}), office.make({dish: 10})

    answers = one_after_the_other(partial(office.cancel, first), partial(office.book, waits))

    assert split(answers)[1] == []
    assert office.saved(waits).status == Status.BOOKED


# One record, one number


def test_book_1_two_estimates_at_one_moment_never_take_one_number():
    # A branch with no counter yet, so its first two bookings meet.
    for _ in range(TIMES):
        office = Office()
        dish = office.item(10)

        answers = at_once(*[partial(office.make, {dish: 1})] * 3)

        assert sorted(booking.number for booking in answers) == [1001, 1002, 1003]


def test_book_14_a_double_tap_at_one_moment_makes_one_record_with_one_number(office):
    for _ in range(TIMES):
        dish, key = office.item(10), uuid.uuid7()

        answers = at_once(*[partial(office.booked, {dish: 8}, key=key)] * 3)

        assert {booking.pk for booking in answers} == {key}
        assert office.lines(answers[0]) == {dish.name: 8}
    counter = BookingCounter.objects.for_business(office.business).for_branch(office.branch).get()
    assert counter.last_number == 1000 + TIMES


def test_book_14_one_form_sent_for_two_customers_at_one_moment_makes_one_record(office):
    """The customer was changed on the form after the first tap. So the two do not meet at the
    customer, and only the counter keeps them apart."""
    dish, other = office.item(100), CustomerFactory(business=office.business)
    for _ in range(TIMES):
        key = uuid.uuid7()

        answers = at_once(
            partial(office.make, {dish: 8}, key=key),
            partial(office.make, {dish: 8}, key=key, customer=other),
        )

        assert split(answers)[1] == []
        assert answers[0] == answers[1]
    assert Booking.objects.for_business(office.business).count() == TIMES


def test_book_12_a_double_tap_on_book_it_books_once(office):
    dish = office.item(10)
    estimate = office.make({dish: 8})

    answers = at_once(*[partial(office.book, estimate)] * 3)

    assert sorted(booked_now for _booking, booked_now in answers) == [False, False, True]


def test_book_16_two_people_who_save_at_one_moment_keep_both_changes(office):
    dish = office.item(100, name="Dish")
    booking = office.booked({dish: 4})

    for pieces in range(4, 4 + TIMES):
        answers = at_once(
            partial(office.change, booking, changes={"note": f"Note {pieces}"}),
            partial(office.change, booking, pieces={dish.pk: Edit(pieces, pieces + 1)}),
        )

        assert split(answers)[1] == []
        assert office.saved(booking).note == f"Note {pieces}"
        assert office.lines(booking) == {"Dish": pieces + 1}


def test_avail_14_and_16_more_time_locks_every_item_and_not_only_the_one_that_was_typed(office):
    """A booking gets a later time back and one more tray in one save. At that moment another one
    takes the plates of the added days."""
    plate, tray = (office.item(10, name=name) for name in ("Plate", "Tray"))
    first = office.trip({plate: 10, tray: 1}, at(14, 14), at(16, 11))

    answers = one_after_the_other(
        partial(
            office.change,
            first,
            changes={"back_at": at(18, 11)},
            pieces={tray.pk: Edit(1, 2)},
        ),
        partial(office.trip, {plate: 5}, at(16, 14), at(17, 11)),
    )

    assert isinstance(answers[1], PiecesShort)
    assert office.short(first) == {}


# A customer that is put together with another


def test_cust_8_nothing_new_goes_to_a_customer_that_is_being_put_together(office):
    right, wrong = (CustomerFactory(business=office.business) for _ in range(2))
    dish = office.item(10)

    answers = one_after_the_other(
        partial(put_together, office.business, wrong.pk, right.pk, office.person),
        partial(office.make, {dish: 1}, customer=wrong),
    )

    assert isinstance(answers[1], Http404)
    assert not Booking.objects.for_business(office.business).exists()


def test_cust_8_an_estimate_saved_a_moment_before_goes_along(office):
    right, wrong = (CustomerFactory(business=office.business) for _ in range(2))
    dish = office.item(10)

    booking, _done = one_after_the_other(
        partial(office.make, {dish: 1}, customer=wrong),
        partial(put_together, office.business, wrong.pk, right.pk, office.person),
    )

    assert office.saved(booking).customer == right


def test_cust_8_a_map_link_typed_at_the_same_moment_is_never_lost(office):
    right, wrong = (CustomerFactory(business=office.business) for _ in range(2))
    place = {"business": office.business, "name": "Home", "town": "Sample Town"}
    VenueFactory(**place, customer=wrong, map_link=f"{MAP}-old")
    home = VenueFactory(**place, customer=right)

    answers = one_after_the_other(
        partial(save_map_link, office.business, home.pk, MAP),
        partial(put_together, office.business, wrong.pk, right.pk, office.person),
    )

    assert split(answers)[1] == []
    home.refresh_from_db()
    assert home.map_link == MAP


def test_cust_8_two_people_who_pick_the_other_one_as_right_never_lose_both(office):
    for _ in range(TIMES):
        one, other = (CustomerFactory(business=office.business) for _ in range(2))

        answers = at_once(
            partial(put_together, office.business, one.pk, other.pk, office.person),
            partial(put_together, office.business, other.pk, one.pk, office.person),
        )

        done, refused = split(answers)
        assert (len(done), len(refused)) == (1, 1)


# The order of the locks, and the clock


#: The one order of ADR-0021, as far as it is built. The homes of a customer come after its
#: bookings, and nothing else locks them.
ORDER = [
    "customers_customer",
    "bookings_bookingcounter",
    "bookings_booking",
    "bookings_venue",
    "stock_item",
    "bills_billcounter",
]


def tables_locked(queries):
    """The tables whose rows were locked, in the order of the locks."""
    found = []
    for query in queries:
        if "FOR NO KEY UPDATE" in query["sql"]:
            found += re.findall(r'FROM "(\w+)"', query["sql"])[:1]
    return found


@pytest.fixture
def acts(office):
    """Every service that locks something, each on records of its own."""
    dish, tray = office.item(100), office.item(100)
    estimate, booking, to_cancel = (office.make({dish: 1}) for _ in range(3))
    twice, right = (CustomerFactory(business=office.business) for _ in range(2))
    office.make({dish: 1}, customer=twice)
    return {
        "make": lambda: office.make({dish: 1, tray: 1}, now=None, day=300),
        "book": lambda: office.book(estimate, now=None),
        "change": lambda: office.change(
            booking, now=None, changes={"customer": right}, pieces={tray.pk: Edit(0, 1)}
        ),
        "cancel": lambda: office.cancel(to_cancel, now=None),
        "send": lambda: keep_sent_day(*office.place, booking.pk),
        "call": lambda: call_again(
            *office.place, booking.pk, uuid.uuid7(), office.person, call_on=at(14).date()
        ),
        "put together": lambda: put_together(office.business, twice.pk, right.pk, office.person),
        "map link": lambda: save_map_link(office.business, office.venue.pk, MAP),
    }


def test_avail_16_every_service_takes_its_locks_in_one_order(acts, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)
    seen = {}
    for name, act in acts.items():
        with CaptureQueriesContext(connection) as queries:
            act()
        seen[name] = tables_locked(queries.captured_queries)

    assert seen == {
        "make": ["customers_customer", "bookings_bookingcounter", "stock_item"],
        "book": ["bookings_booking", "stock_item"],
        "change": ["customers_customer", "bookings_booking", "stock_item"],
        "cancel": ["bookings_booking", "stock_item"],
        "send": ["bookings_booking"],
        "call": ["bookings_booking"],
        "put together": ["customers_customer", "bookings_booking", "bookings_venue"],
        "map link": ["bookings_venue"],
    }
    for tables in seen.values():
        assert tables == sorted(tables, key=ORDER.index)


def test_a_save_that_waited_reads_the_clock_after_its_locks(acts, monkeypatch):
    """Or it would decide with the time of before it waited."""
    # A map link has no moment.
    del acts["map link"]
    for name, act in acts.items():
        with CaptureQueriesContext(connection) as queries:
            read_after = []

            def clock(queries=queries, read_after=read_after):
                read_after.append(len(tables_locked(queries.captured_queries)))
                return NOW

            monkeypatch.setattr(timezone, "now", clock)
            act()
            monkeypatch.undo()
            locks = len(tables_locked(queries.captured_queries))

        # Putting two customers together only writes the moment down, after its first lock.
        assert read_after, name
        assert min(read_after) == (1 if name == "put together" else locks), name
