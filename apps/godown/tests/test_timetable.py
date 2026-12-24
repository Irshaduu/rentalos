"""What the godown does next, and its timetable (docs/rules/godown.md, The timetable; HOME-5).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest

from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to
from apps.godown.selectors import Doing, next_steps, timetable
from apps.godown.tests.conftest import Yard

BORROWED = {"name": "Fountain", "lender": "Another event group", "pieces": 3, "rent": Decimal(9)}


@pytest.fixture
def dish(yard):
    return yard.item(1000, name="Dish")


def moves(day_or_late):
    return [
        (move.booking.number, str(move.way), move.at, move.pieces, str(move.status.word))
        for move in day_or_late
    ]


def shown(yard, now=NOW):
    return timetable(*yard.place, now)


def step_of(yard, booking, now=NOW):
    return next_steps(*yard.place, [yard.saved(booking)], now)[booking.pk]


# The timetable


def test_godown_1_each_day_has_its_loads_by_the_clock_going_out_and_coming_back(yard, dish):
    evening = yard.trip({dish: 4}, at(12, 18), at(14, 11), borrowed={uuid.uuid7(): BORROWED})
    noon = yard.trip({dish: 5}, at(12, 12), at(12, 15))
    away = yard.trip({dish: 6}, at(11, 9), at(12, 13), now=at(11, 8))
    yard.leaves(away, now=at(11, 9))

    found = shown(yard)

    assert found.late == []
    # Today and tomorrow always, and then only a day that has a load.
    assert [day.date for day in found.days] == [on(12), on(13), on(14)]
    assert moves(found.today.moves) == [
        (noon.number, "out", at(12, 12), 5, "To load"),
        (away.number, "back", at(12, 13), 6, "Out"),
        (noon.number, "back", at(12, 15), 5, "Booked"),
        (evening.number, "out", at(12, 18), 7, "To load"),
    ]
    assert (found.today.going_out, found.today.coming_back) == (2, 2)
    assert found.days[1].moves == []


def test_godown_1_it_looks_8_days_ahead(yard, dish):
    last = yard.trip({dish: 1}, at(19, 23), at(21, 11))
    yard.trip({dish: 1}, at(20), at(21, 11))

    found = shown(yard)

    assert [day.date for day in found.days] == [on(12), on(13), on(19)]
    assert moves(found.days[-1].moves) == [(last.number, "out", at(19, 23), 1, "To load")]


def test_godown_1_only_what_is_booked_or_out_is_on_it(yard, dish):
    yard.make({dish: 1}, day=14)
    yard.cancel(yard.booked({dish: 1}, day=14))
    move_to(yard.booked({dish: 1}, day=14), Status.BACK, NOW)
    elsewhere = Yard()
    elsewhere.booked({elsewhere.item(): 1}, day=14)

    assert [day.moves for day in shown(yard).days] == [[], []]


def test_godown_2_a_load_is_late_from_the_day_after_it_was_due(yard, dish):
    waits = yard.trip({dish: 2}, at(12, 9), at(13, 9), now=at(12, 8))
    away = yard.trip({dish: 3}, at(10, 9), at(12, 9), now=at(10, 8))
    yard.leaves(away, now=at(10, 9))

    # On its own day it stays in that day's list, also when its time has passed.
    today = shown(yard, at(12, 23))
    assert today.late == []
    assert [number for number, *_ in moves(today.today.moves)] == [waits.number, away.number]
    after = shown(yard, at(13))
    assert moves(after.late) == [
        (waits.number, "out", at(12, 9), 2, "Not marked Out"),
        (away.number, "back", at(12, 9), 3, "Not back yet"),
    ]
    assert [move.days_late for move in after.late] == [1, 1]
    # The way back of the one that waits is not late: it never left.
    assert moves(after.today.moves) == [(waits.number, "back", at(13, 9), 2, "Booked")]


def test_godown_2_the_longest_late_stands_first(yard, dish):
    for start, end in ((8, 11), (5, 9), (7, 10)):
        booking = yard.trip({dish: 1}, at(start, 9), at(end, 9), now=at(start, 8))
        yard.leaves(booking, now=at(start, 9))

    assert [move.days_late for move in shown(yard).late] == [3, 2, 1]


def test_godown_11_a_second_load_stands_first_under_today_and_is_never_late(yard, dish):
    booking = yard.trip({dish: 6}, at(8, 9), at(10, 9), now=at(8, 8))
    yard.leaves(booking, now=at(8, 9))
    first = yard.trip({dish: 1}, at(12, 11), at(13, 9))
    yard.change(booking, now=at(9), pieces={dish.pk: Edit(6, 8)})

    found = shown(yard)

    assert moves(found.late) == [(booking.number, "back", at(10, 9), 6, "Not back yet")]
    assert moves(found.today.moves) == [
        (booking.number, "out", None, 2, "To load"),
        (first.number, "out", at(12, 11), 1, "To load"),
    ]


def test_a_load_that_left_early_is_on_the_day_it_comes_back(yard, dish):
    booking = yard.trip({dish: 6}, at(14, 9), at(15, 9))
    yard.leaves(booking)

    assert [day.date for day in shown(yard).days if day.moves] == [on(15)]


# The next step


def test_home_5_the_next_step_is_mark_out_and_is_due_on_the_day_of_the_loading(yard, dish):
    booking = yard.trip({dish: 6}, at(13, 14), at(15, 9))

    step = step_of(yard, booking)

    assert (step.doing, step.due_at, step.pieces) == (Doing.MARK_OUT, at(13, 14), 6)
    assert (step.is_due, step.days_late, step.is_second) == (False, 0, False)
    assert step_of(yard, booking, at(13, 0)).is_due
    late = step_of(yard, booking, at(15, 8))
    assert (late.is_due, late.days_late) == (True, 2)


def test_home_5_then_the_return_check_from_the_day_it_is_due_back(yard, dish):
    booking = yard.trip({dish: 6}, at(12, 14), at(14, 11))
    yard.leaves(booking, {"Dish": 5})

    step = step_of(yard, booking)

    assert (step.doing, step.due_at, step.pieces) == (Doing.RETURN_CHECK, at(14, 11), 5)
    assert not step.is_due
    assert step_of(yard, booking, at(14, 1)).is_due
    assert step_of(yard, booking, at(16)).days_late == 2


def test_godown_11_a_second_load_comes_before_the_return_check(yard, dish):
    booking = yard.trip({dish: 6}, at(12, 14), at(14, 11))
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(6, 9)})

    step = step_of(yard, booking, at(17))

    assert (step.doing, step.is_second, step.pieces) == (Doing.MARK_OUT, True, 3)
    assert (step.due_at, step.is_due, step.days_late) == (None, True, 0)


def test_there_is_no_step_before_it_is_booked_or_after_it_is_counted(yard, dish):
    estimate, booking = yard.make({dish: 1}), yard.booked({dish: 1})
    move_to(booking, Status.BACK, NOW)

    steps = next_steps(*yard.place, [estimate, booking], NOW)

    assert steps == {estimate.pk: None, booking.pk: None}


def test_the_steps_of_many_bookings_cost_two_queries(yard, dish, django_assert_num_queries):
    bookings = [yard.booked({dish: 1}, borrowed={uuid.uuid7(): BORROWED}) for _ in range(5)]

    with django_assert_num_queries(2):
        steps = next_steps(*yard.place, bookings, NOW)

    assert [step.pieces for step in steps.values()] == [4] * 5
