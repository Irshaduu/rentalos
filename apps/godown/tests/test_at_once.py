"""Two people at the same moment in the godown (docs/rules/godown.md; AVAIL-16).

Each call has its own thread and its own connection to PostgreSQL. Which one comes first is left to
chance, so most of these run a few times.
"""

import uuid
from decimal import Decimal
from functools import partial

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.selectors import mark_of_what_left
from apps.bookings.services import Edit, LeftMeanwhile, LoadChanged, PiecesShort, give_time_back
from apps.bookings.tests.conftest import NOW, at
from apps.bookings.tests.test_at_once import (
    ORDER,
    one_after_the_other,
    split,
    tables_locked,
)
from apps.core.tests.at_once import at_once
from apps.godown.selectors import loading_sheet
from apps.godown.services import (
    CountedMeanwhile,
    print_sheet,
    set_borrowed_price,
    undo_give_back,
)

pytestmark = pytest.mark.django_db(transaction=True)

TIMES = 4


def test_godown_6_a_double_tap_at_one_moment_makes_one_load(yard):
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = yard.trip({dish: 8}, at(12, 14), at(14, 11))
        mark = yard.load(booking).mark

        answers = at_once(*[partial(yard.leaves, booking, {dish.name: 6}, mark=mark)] * 3)

        assert sorted(done_now for _out, done_now in answers) == [False, False, True]
        assert len({out.pk for out, _now in answers}) == 1
        assert yard.parts(booking) == {dish.name: (6, 6)}
        yard.assert_everything_agrees()


def test_godown_7_a_change_of_the_office_at_that_moment_is_never_lost_or_marked_unseen(yard):
    """Either the load leaves as the godown saw it and the new pieces wait, or the godown looks
    again."""
    for _ in range(TIMES):
        dish = yard.item(100)
        booking = yard.trip({dish: 8}, at(12, 14), at(14, 11))
        mark = yard.load(booking).mark

        left, changed = at_once(
            partial(yard.leaves, booking, mark=mark),
            partial(yard.change, booking, pieces={dish.pk: Edit(8, 11)}),
        )

        assert changed[1]
        if isinstance(left, LoadChanged):
            assert yard.parts(booking) == {dish.name: (11, 0)}
        else:
            assert left[1]
            assert yard.parts(booking) == {dish.name: (11, 8)}
        yard.assert_everything_agrees()


def test_book_16_pieces_added_on_a_page_that_never_saw_the_load_leave_are_looked_at_again(yard):
    """The page of the office says what had left when it opened. Either its pieces come first, and
    the godown looks again, or the load leaves first, and the office does."""
    for _ in range(TIMES):
        dish = yard.item(100)
        booking = yard.trip({dish: 8}, at(12, 14), at(14, 11))
        mark = yard.load(booking).mark

        left, changed = at_once(
            partial(yard.leaves, booking, mark=mark),
            partial(
                yard.change,
                booking,
                left_mark=mark_of_what_left([]),
                pieces={dish.pk: Edit(8, 11)},
            ),
        )

        if isinstance(left, LoadChanged):
            assert changed[1]
            assert yard.parts(booking) == {dish.name: (11, 0)}
        else:
            assert left[1]
            assert isinstance(changed, LeftMeanwhile)
            assert yard.parts(booking) == {dish.name: (8, 8)}
        yard.assert_everything_agrees()


def test_godown_9_two_who_undo_at_one_moment_undo_once(yard):
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = yard.trip({dish: 8}, at(12, 14), at(14, 11))
        out, _now = yard.leaves(booking, {dish.name: 5})

        answers = at_once(*[partial(yard.undo, booking, out=out)] * 3)

        assert sorted(done_now for _out, done_now in answers) == [False, False, True]
        assert yard.parts(booking) == {dish.name: (8, 0)}
        yard.assert_everything_agrees()


def test_avail_16_more_loaded_and_a_new_booking_at_one_moment_see_each_other(yard):
    """The truck is never refused, so when the booking comes second it is."""
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = yard.trip({dish: 4}, at(12, 14), at(14, 11))
        estimate = yard.trip({dish: 6}, at(12, 15), at(14, 11), booked=False)

        answers = at_once(
            partial(yard.leaves, booking, {dish.name: 5}), partial(yard.book, estimate)
        )

        assert all(isinstance(refused, PiecesShort) for refused in split(answers)[1])
        assert yard.parts(booking) == {dish.name: (5, 5)}
        booked = yard.saved(estimate).status == Status.BOOKED
        # Booked first, it is short now, and its page says so.
        assert yard.short(estimate) == {dish.name: 1}
        assert booked == (split(answers)[1] == [])


def test_godown_5_two_people_print_at_one_moment_and_get_one_paper(yard):
    for _ in range(TIMES):
        booking = yard.trip({yard.item(10): 8}, at(12, 14), at(14, 11))

        one, other = at_once(*[partial(prints, yard, booking)] * 2)

        assert one.pk != other.pk
        assert (one.copy, other.copy) == (1, 1)
        assert one.mark == other.mark


def test_godown_5_a_print_at_the_moment_of_a_change_is_right_or_known_as_old(yard):
    """It holds the booking before the change, and then a new print is asked for; or after it."""
    for _ in range(TIMES):
        dish = yard.item(100)
        booking = yard.trip({dish: 8}, at(12, 14), at(14, 11))
        before = loading_sheet(*yard.place, yard.saved(booking)).mark

        one, _changed = at_once(
            partial(prints, yard, booking),
            partial(yard.change, booking, pieces={dish.pk: Edit(8, 11)}),
        )

        sheet = loading_sheet(*yard.place, yard.saved(booking))
        assert one.mark in (before, sheet.mark)
        assert sheet.last == one
        assert sheet.is_old == (one.mark == before)


def prints(yard, booking, now=None):
    return print_sheet(*yard.place, booking.pk, uuid.uuid7(), yard.person, now=now)


# The return check, and what comes back later


FOUNTAIN = {"name": "Fountain", "lender": "Another event group", "pieces": 3, "rent": Decimal(9)}


def out_and_borrowed(yard, dish, pieces=8):
    booking = yard.trip({dish: pieces}, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})
    yard.leaves(booking)
    return booking


def test_godown_15_a_double_tap_at_one_moment_makes_one_count(yard):
    for _ in range(TIMES):
        dish = yard.item(10)
        booking, key = out_and_borrowed(yard, dish), uuid.uuid7()
        sent = {"counts": yard.counts(booking, {dish.name: (6, 1)}), "after": "", "key": key}

        answers = at_once(*[partial(yard.counted, booking, **sent)] * 3)

        assert sorted(saved_now for _check, saved_now in answers) == [False, False, True]
        assert yard.gone(booking) == {(dish.name, "missing"): 2, (dish.name, "broken"): 1}
        yard.assert_everything_agrees()


def test_godown_17_two_people_who_count_at_one_moment_never_both_count(yard):
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = out_and_borrowed(yard, dish)

        answers = at_once(
            *[
                partial(
                    yard.counted,
                    booking,
                    counts=yard.counts(booking, {dish.name: (back, 0)}),
                    after="",
                )
                for back in (7, 5)
            ]
        )

        saved, refused = split(answers)
        assert len(saved) == 1
        assert [type(one) for one in refused] == [CountedMeanwhile]
        yard.assert_everything_agrees()


def test_godown_15_a_count_and_an_undo_of_the_load_at_one_moment_are_one_story(yard):
    """Either it never left, or it is counted: never both."""
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = out_and_borrowed(yard, dish)
        out, counts = yard.last_out(booking), yard.counts(booking)

        answers = at_once(
            partial(yard.undo, booking, out=out),
            partial(yard.counted, booking, counts=counts, after=""),
        )

        assert len(split(answers)[1]) == 1
        assert yard.saved(booking).status in (Status.BOOKED, Status.BACK)
        yard.assert_everything_agrees()


def test_godown_11_pieces_added_and_a_count_at_one_moment_are_one_story(yard):
    """Either the pieces wait and the count asks for them first, or it is Back and takes no more."""
    for _ in range(TIMES):
        dish = yard.item(100)
        booking = yard.trip({dish: 8}, at(12, 9), at(14, 11), now=at(12, 8))
        yard.leaves(booking)
        counts = yard.counts(booking)

        answers = at_once(
            partial(yard.change, booking, pieces={dish.pk: Edit(8, 10)}),
            partial(yard.counted, booking, counts=counts, after=""),
        )

        assert [type(one) for one in split(answers)[1]] == [ValidationError]
        assert (yard.saved(booking).status, yard.parts(booking)) in (
            (Status.OUT, {dish.name: (10, 8)}),
            (Status.BACK, {dish.name: (8, 8)}),
        )
        yard.assert_everything_agrees()


def test_godown_19_two_who_mark_the_same_pieces_never_mark_more_than_are_missing(yard):
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = out_and_borrowed(yard, dish)
        yard.counted(booking, {dish.name: (6, 0)})
        row = yard.missing_row(booking, dish.name)

        answers = at_once(*[partial(yard.came_back, booking, "", whole=2, row=row)] * 2)

        assert len(split(answers)[1]) == 1
        assert yard.gone(booking) == {}
        yard.assert_everything_agrees()


def test_godown_17_a_new_count_and_a_piece_that_comes_back_at_one_moment_are_one_story(yard):
    """Whichever comes second sees the first one, and is refused."""
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = out_and_borrowed(yard, dish)
        yard.counted(booking, {dish.name: (6, 0)})
        row, last = yard.missing_row(booking, dish.name), yard.last_check(booking)

        answers = at_once(
            partial(yard.came_back, booking, "", whole=1, row=row),
            partial(yard.counted, booking, counts=yard.counts(booking), after=str(last.pk)),
        )

        assert [type(one) for one in split(answers)[1]] == [ValidationError]
        yard.assert_everything_agrees()


def test_borrow_4_two_who_give_back_never_give_more_than_came_back(yard):
    for _ in range(TIMES):
        booking = out_and_borrowed(yard, yard.item(10))
        yard.counted(booking)

        answers = at_once(*[partial(yard.give_back, booking, "Fountain", 2)] * 2)

        assert len(split(answers)[1]) == 1
        assert yard.owed(booking) == {"Fountain": 1}


def test_avail_16_an_undo_and_a_new_booking_at_one_moment_see_each_other(yard):
    """The undo is a fact and never refused, so when the booking comes second it is."""
    for _ in range(TIMES):
        dish = yard.item(10)
        booking = out_and_borrowed(yard, dish)
        yard.counted(booking, {dish.name: (4, 0)})
        (step,), _now = yard.came_back(booking, dish.name, whole=4)
        estimate = yard.make({dish: 10})

        answers = at_once(partial(yard.undo_came_back, step), partial(yard.book, estimate))

        assert all(isinstance(refused, PiecesShort) for refused in split(answers)[1])
        # Booked first, it is short now, and its page says so.
        assert yard.short(estimate) == {dish.name: 4}


@pytest.fixture
def came_back_and_booked(yard):
    """The two ends of a wrong tap: its undo, and a load that takes all 10 dishes with them."""
    dish = yard.item(10, name="Dish")
    booking = out_and_borrowed(yard, dish)
    yard.counted(booking, {"Dish": (4, 0)})
    (step,), _now = yard.came_back(booking, "Dish", whole=4)
    other = yard.booked({dish: 10})
    return booking, partial(yard.undo_came_back, step), partial(yard.leaves, other)


def test_godown_24_an_undo_that_waited_for_a_load_sees_that_the_pieces_left(
    yard, came_back_and_booked
):
    booking, undo, leaves = came_back_and_booked

    (_out, done_now), refused = one_after_the_other(leaves, undo)

    assert done_now
    assert isinstance(refused, ValidationError)
    assert yard.gone(booking) == {}
    yard.assert_everything_agrees()


def test_godown_8_and_24_a_load_that_waited_for_the_undo_leaves_all_the_same(
    yard, came_back_and_booked
):
    booking, undo, leaves = came_back_and_booked

    (_steps, undone_now), (_out, left_now) = one_after_the_other(undo, leaves)

    assert (undone_now, left_now) == (True, True)
    assert yard.gone(booking) == {("Dish", "missing"): 4}
    yard.assert_everything_agrees()


# The order of the locks, and the clock


@pytest.fixture
def acts(yard):
    """Every service of a load, each on records of its own."""
    dish, tray = yard.item(100), yard.item(100)

    def booking():
        return yard.trip({dish: 1, tray: 1}, at(12, 14), at(14, 11))

    to_leave, to_undo, to_wait, to_print = booking(), booking(), booking(), booking()
    out, _now = yard.leaves(to_undo)
    yard.leaves(to_wait)
    to_count, counted, came, given = (out_and_borrowed(yard, dish, 9) for _ in range(4))
    for one in (counted, came, given):
        yard.counted(one, {dish.name: (6, 0)})
    (step,), _now = yard.came_back(came, dish.name, whole=1)
    time, _now = yard.give_back(given, "Fountain", 1)
    fountain = yard.borrowed(given, "Fountain")
    return {
        "print": lambda: prints(yard, to_print),
        "count": lambda: yard.counted(to_count, now=None),
        "count again": lambda: yard.counted(counted, now=None),
        "came back": lambda: yard.came_back(given, dish.name, whole=1, now=None),
        "undo came back": lambda: yard.undo_came_back(step, now=None),
        "give back": lambda: yard.give_back(given, "Fountain", 1, now=None),
        "undo give back": lambda: undo_give_back(*yard.place, time.pk, yard.person),
        "price": lambda: set_borrowed_price(
            *yard.place, fountain.pk, yard.person, price=Decimal(9000)
        ),
        "mark out": lambda: yard.leaves(to_leave, now=None),
        "undo": lambda: yard.undo(to_undo, out=out, now=None),
        "time back": lambda: give_time_back(
            *yard.place, to_wait.pk, yard.person, back_at=at(15, 11)
        ),
    }


def test_avail_16_every_service_of_a_load_takes_its_locks_in_the_one_order(acts, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)
    seen = {}
    for name, act in acts.items():
        with CaptureQueriesContext(connection) as queries:
            act()
        seen[name] = tables_locked(queries.captured_queries)

    assert seen == {
        "print": ["bookings_booking"],
        "mark out": ["bookings_booking", "stock_item"],
        "undo": ["bookings_booking", "stock_item"],
        # The status is looked at first, under the same lock.
        "time back": ["bookings_booking", "bookings_booking", "stock_item"],
        "count": ["bookings_booking", "stock_item"],
        "count again": ["bookings_booking", "stock_item"],
        "came back": ["bookings_booking", "stock_item"],
        "undo came back": ["bookings_booking", "stock_item"],
        # A borrowed item is never stock (BORROW-2).
        "give back": ["bookings_booking"],
        "undo give back": ["bookings_booking"],
        "price": ["bookings_booking"],
    }
    for tables in seen.values():
        assert tables == sorted(tables, key=ORDER.index)


def test_a_load_that_waited_reads_the_clock_after_its_locks(acts, monkeypatch):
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

        assert read_after, name
        assert min(read_after) == locks, name
