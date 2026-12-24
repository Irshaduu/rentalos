"""Two people at the same moment in the godown (docs/rules/godown.md; AVAIL-16).

Each call has its own thread and its own connection to PostgreSQL. Which one comes first is left to
chance, so most of these run a few times.
"""

import uuid
from functools import partial

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.services import Edit, LoadChanged, PiecesShort, give_time_back
from apps.bookings.tests.conftest import NOW, at
from apps.bookings.tests.test_at_once import ORDER, split, tables_locked
from apps.core.tests.at_once import at_once
from apps.godown.selectors import loading_sheet
from apps.godown.services import print_sheet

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
    return {
        "print": lambda: prints(yard, to_print),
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
