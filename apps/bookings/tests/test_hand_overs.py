"""Hand-overs, and how they stand beside a shortage (docs/rules/availability.md, Hand-overs).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from datetime import timedelta

import pytest

from apps.bookings.hand_overs import hand_overs
from apps.bookings.models import Status
from apps.bookings.tests.conftest import NOW, at
from apps.bookings.tests.factories import move_to
from apps.stock.holds import Hold, HoldKind
from apps.stock.models import Why
from apps.stock.services import change_count

OWNED = 10


def hold(number, pieces, starts, back_at, kind=HoldKind.BOOKED, **more):
    """What booking `number` holds, as the source gives it."""
    return Hold(
        item=uuid.UUID(int=1),
        pieces=pieces,
        starts=starts,
        ends=more.get("ends", back_at),
        kind=kind,
        booking=uuid.UUID(int=number),
        number=number,
        customer="Sample Events",
        event="Wedding",
        back_at=back_at,
    )


def handed(*holds, owned=OWNED, now=NOW):
    """The hand-overs as (from, to, pieces)."""
    return [
        (hand.given_by.number, hand.taken_by.number, hand.pieces)
        for hand in hand_overs(owned, holds, now)
    ]


def test_avail_18_a_booking_waits_for_the_pieces_it_cannot_leave_without():
    out = hold(1, 8, at(11), at(13, 11), HoldKind.OUT)
    next_one = hold(2, 6, at(13, 14), at(15, 11))

    # 2 are in the godown, so it needs 4 of the 8 that come back.
    assert handed(out, next_one) == [(1, 2, 4)]


def test_avail_18_with_enough_in_the_godown_there_is_no_hand_over():
    out = hold(1, 4, at(11), at(13, 11), HoldKind.OUT)

    assert handed(out, hold(2, 6, at(13, 14), at(15, 11))) == []


def test_avail_18_it_works_between_two_bookings_that_have_not_left_yet():
    first = hold(1, 8, at(14), at(15, 11))

    assert handed(first, hold(2, 8, at(15, 11), at(17))) == [(1, 2, 6)]


@pytest.mark.parametrize(
    ("back_at", "shows"),
    [
        pytest.param(at(13, 14), True, id="exactly two days before"),
        pytest.param(at(13, 13, 59), False, id="a minute more"),
        pytest.param(at(15, 14), True, id="at the same minute"),
        pytest.param(at(15, 14, 1), False, id="a minute after the loading"),
    ],
)
def test_avail_18_it_shows_only_when_the_return_is_at_most_2_days_before(back_at, shows):
    out = hold(1, 8, at(11), back_at, HoldKind.OUT)

    assert bool(handed(out, hold(2, 8, at(15, 14), at(17)))) == shows


def test_avail_18_two_loads_never_wait_for_the_same_pieces():
    out = hold(1, 10, at(11), at(13, 9), HoldKind.OUT)

    assert handed(out, hold(2, 6, at(13, 10), at(15)), hold(3, 4, at(13, 11), at(15))) == [
        (1, 2, 6),
        (1, 3, 4),
    ]


def test_avail_18_of_two_returns_the_first_that_is_enough_is_the_one_it_waits_for():
    first, second = (hold(n, 5, at(11), at(13, 8 + n), HoldKind.OUT) for n in (1, 2))

    # Either one would do, so neither looks needed alone. It waits for the first.
    assert handed(first, second, hold(3, 5, at(13, 14), at(15))) == [(1, 3, 5)]
    assert handed(first, second, hold(3, 7, at(13, 14), at(15))) == [(1, 3, 5), (2, 3, 2)]


def test_avail_18_a_return_that_another_load_took_goes_to_that_one():
    first, second = (hold(n, 5, at(11), at(13, 8 + n), HoldKind.OUT) for n in (1, 2))
    took_it = hold(3, 5, at(13, 9), at(15))

    assert handed(first, second, took_it, hold(4, 5, at(13, 14), at(15))) == [
        (1, 3, 5),
        (2, 4, 5),
    ]


def test_avail_19_a_late_load_is_no_hand_over():
    late = hold(1, 8, at(8), at(11, 11), HoldKind.OUT, ends=None)

    assert handed(late, hold(2, 6, at(12, 14), at(15))) == []


def test_avail_19_the_pieces_of_a_late_load_are_never_taken_for_pieces_in_the_godown():
    # It was due days ago, and nobody knows when it comes. So 2 are there, and 4 are waited for.
    late = hold(1, 4, at(7), at(9, 11), HoldKind.OUT, ends=None)
    out = hold(2, 4, at(10), at(12, 11), HoldKind.OUT)

    assert handed(late, out, hold(3, 6, at(12, 14), at(15))) == [(2, 3, 4)]


def test_avail_19_a_load_due_back_earlier_today_is_a_plain_hand_over():
    due = hold(1, 8, at(10), at(12, 9), HoldKind.OUT, ends=at(13))

    assert handed(due, hold(2, 6, at(12, 14), at(15))) == [(1, 2, 4)]
    # A load that nobody marked Out leaves now at the earliest, so it waits too.
    assert handed(due, hold(2, 6, at(12, 8), at(15))) == [(1, 2, 4)]


def test_avail_18_a_missing_piece_is_never_handed_over():
    missing = hold(1, 8, at(10), at(12, 9), HoldKind.MISSING, ends=None)

    assert handed(missing, hold(2, 6, at(13), at(15))) == []


def test_avail_18_a_trip_that_is_over_waits_for_nothing():
    never_left = hold(2, 6, at(10), at(12, 9, 30), ends=at(13))
    out = hold(1, 8, at(10), at(12, 9), HoldKind.OUT, ends=at(13))

    assert handed(out, never_left) == []


# With real bookings, and beside the shortage


def names(hands, which):
    return [(getattr(hand, which).number, hand.pieces) for hand in hands]


@pytest.mark.django_db
def test_avail_18_both_bookings_show_the_hand_over(office):
    dish = office.item(10)
    first = office.out({dish: 8}, at(11, 14), at(13, 11))
    second = office.trip({dish: 6}, at(13, 14), at(15, 11))

    look = office.look(second)

    assert names(look.waits_for, "given_by") == [(first.number, 4)]
    assert names(office.look(first).gives_to, "taken_by") == [(second.number, 4)]
    assert (look.short, look.gives_to) == ([], [])


@pytest.mark.django_db
def test_avail_20_once_the_first_booking_is_counted_the_hand_over_is_gone(office):
    dish = office.item(10)
    first = office.out({dish: 8}, at(11, 14), at(13, 11))
    second = office.trip({dish: 6}, at(13, 14), at(15, 11))

    move_to(first, Status.BACK, at(13, 11))

    look = office.look(second, now=at(13, 11, 30))
    assert (look.waits_for, look.short) == ([], [])


@pytest.mark.django_db
def test_avail_19_a_late_load_shows_as_waited_for_and_never_as_a_hand_over(office):
    dish = office.item(10)
    late = office.out({dish: 8}, at(8, 14), at(10, 11), now=at(8, 9))
    # Booked while the load was expected back in time.
    waits = office.trip({dish: 6}, at(13, 14), at(15, 11), now=at(9, 9))
    assert names(office.look(waits, now=at(9, 9)).waits_for, "given_by") == []

    (line,) = office.look(waits).short

    assert office.look(waits).waits_for == []
    assert (line.look.short, line.look.due_today, line.look.short_anyway) == (4, (), 0)
    ((load),) = line.look.late
    assert (load.hold.number, load.pieces, load.hold.days_late) == (late.number, 4, 2)


@pytest.mark.django_db
def test_avail_19_a_load_due_back_earlier_today_is_named_once_with_what_is_short(office):
    """The order of the loads gives other numbers than the shortage when two of them leave today,
    so a booking says only the one of its shortage."""
    dish, tray = office.item(10, name="Dish"), office.item(10, name="Tray")
    due = office.out({dish: 8, tray: 4}, at(10, 14), at(12, 9))
    first = office.trip({dish: 4, tray: 5}, at(12, 15), at(15, 11), now=at(11, 9))
    second = office.trip({dish: 2, tray: 4}, at(12, 18), at(15, 11), now=at(11, 9))

    def said(booking):
        look = office.look(booking)
        assert look.waits_for == []
        return {
            one.line.item.name: [(load.hold.number, load.pieces) for load in one.look.due_today]
            for one in look.short
        }

    assert said(first) == {"Dish": [(due.number, 4)], "Tray": [(due.number, 3)]}
    assert said(second) == {"Dish": [(due.number, 2)], "Tray": [(due.number, 3)]}
    assert all(one.look.short_anyway == 0 for one in office.look(first).short)


@pytest.mark.django_db
def test_avail_19_a_load_due_back_earlier_today_is_a_hand_over_for_a_load_of_tomorrow(office):
    dish = office.item(10)
    due = office.out({dish: 8}, at(10, 14), at(12, 9))
    tomorrow = office.trip({dish: 6}, at(13, 14), at(15, 11), now=at(11, 9))

    look = office.look(tomorrow)

    # Nothing is short until midnight has passed, and it waits for that load all the same.
    assert (names(look.waits_for, "given_by"), look.short) == ([(due.number, 4)], [])


@pytest.mark.django_db
def test_avail_17_a_trip_inside_a_longer_one_is_short_on_both(office):
    """At its loading the long trip has enough. A count that only looked there would show it in
    order, and the short one in red."""
    dish = office.item(10)
    long = office.trip({dish: 6}, at(14, 9), at(19, 11))
    inside = office.trip({dish: 4}, at(16, 9), at(17, 11))

    change_count(
        *office.place, uuid.uuid7(), office.person, item=dish, pieces=2, why=Why.LOST, warned=True
    )

    assert office.short(long) == office.short(inside) == {dish.name: 2}
    assert office.look(long).waits_for == office.look(inside).waits_for == []


@pytest.mark.django_db
def test_avail_18_the_numbers_of_many_bookings_come_with_the_same_queries(
    office, django_assert_num_queries
):
    from apps.bookings.selectors import look_at_bookings

    items = [office.item(20) for _ in range(4)]
    bookings = [
        office.trip({item: 8 for item in items}, start, start + timedelta(days=1))
        for start in (at(14, 14), at(15, 14), at(16, 14), at(17, 14))
    ]

    # The lines, the pieces owned, and the two sources: other lines with their bookings, and what
    # is gone.
    with django_assert_num_queries(5):
        found = look_at_bookings(*office.place, bookings, NOW)

    assert [len(found[booking.pk].lines) for booking in bookings] == [4] * 4
    with django_assert_num_queries(5):
        look_at_bookings(*office.place, bookings[:1], NOW)
