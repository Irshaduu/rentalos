"""What is available over a stretch of time, on made-up holds (docs/rules/availability.md).

No database here. The holds of real bookings: apps/bookings/tests/test_holds.py.
"""

import itertools
import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from django.utils import timezone

from apps.stock.availability import (
    Day,
    ShortDay,
    days_from,
    first_short_day,
    is_red_on_a_booking,
    look_at_trip,
    standing_at,
    standing_on,
    standing_over,
)
from apps.stock.holds import Hold, HoldKind

OWNED = 10
OURS, THEIRS = uuid.uuid7(), uuid.uuid7()


def at(day, hour=0, minute=0):
    """A time in December 2026, in India."""
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.get_default_timezone())


def hold(pieces, starts, ends=None, kind=HoldKind.BOOKED, booking=THEIRS, back_at=None):
    return Hold(
        item=uuid.uuid7(),
        pieces=pieces,
        starts=starts,
        ends=ends,
        kind=kind,
        booking=booking,
        number=1001,
        customer="Sample Events",
        event="Wedding",
        back_at=back_at or ends or starts,
    )


def available(holds, start, end, **how):
    return standing_over(OWNED, holds, start, end, **how).available


def test_avail_1_with_nothing_held_everything_owned_is_available():
    assert available([], at(10), at(12)) == OWNED


def test_avail_1_the_most_held_at_one_moment_counts_never_the_sum():
    # Never out together: 4 come back before the 5 leave.
    holds = [hold(4, at(10), at(11)), hold(5, at(12), at(13))]

    assert available(holds, at(10), at(14)) == 5


def test_avail_1_two_that_meet_for_one_minute_count_together():
    holds = [hold(4, at(10), at(12, 11, 1)), hold(5, at(12, 11), at(13))]

    assert available(holds, at(10), at(14)) == 1


def test_avail_1_a_hold_outside_the_stretch_takes_nothing():
    holds = [hold(4, at(8), at(10)), hold(5, at(12), at(13))]

    assert available(holds, at(10), at(12)) == OWNED


def test_avail_1_a_hold_that_began_before_the_stretch_counts():
    assert available([hold(4, at(8), at(11))], at(10), at(12)) == 6


def test_avail_1_the_quick_answer_equals_a_slow_count_of_every_moment():
    """Every group of three holds on a short line of time, against each stretch of it."""
    line = range(5)
    shapes = [(start, end) for start in line[:-1] for end in [*line[start + 1 :], None]]
    for group in itertools.combinations_with_replacement(shapes, 3):
        holds = [
            hold(pieces, at(10 + start), None if end is None else at(10 + end))
            for pieces, (start, end) in zip((1, 2, 4), group, strict=True)
        ]
        for start, end in itertools.combinations(line, 2):
            slow = min(
                OWNED
                - sum(
                    pieces
                    for pieces, (first, last) in zip((1, 2, 4), group, strict=True)
                    if first <= moment and (last is None or moment < last)
                )
                for moment in range(start, end)
            )
            assert available(holds, at(10 + start), at(10 + end)) == slow, (group, start, end)


def test_avail_2_a_load_back_at_11_and_another_leaving_at_11_share_the_pieces():
    holds = [hold(8, at(10), at(12, 11)), hold(8, at(12, 11), at(14))]

    assert available(holds, at(10), at(14)) == 2


def test_avail_4_and_6_a_hold_with_no_end_holds_for_ever():
    for kind in (HoldKind.OUT, HoldKind.MISSING, HoldKind.BROKEN):
        holds = [hold(3, at(10), None, kind)]

        assert available(holds, at(10), at(11)) == 7
        assert available(holds, at(30), at(31)) == 7


def test_avail_8_a_day_shows_its_lowest_count():
    holds = [hold(4, at(12, 9), at(12, 10)), hold(7, at(12, 18), at(13))]

    assert standing_on(OWNED, holds, date(2026, 12, 12), at(1)).available == 3


def test_avail_8_a_day_ends_at_midnight_in_india():
    holds = [hold(4, at(13), at(14))]

    assert standing_on(OWNED, holds, date(2026, 12, 12), at(1)).available == OWNED
    assert standing_on(OWNED, holds, date(2026, 12, 13), at(1)).available == 6
    assert standing_on(OWNED, holds, date(2026, 12, 14), at(1)).available == OWNED


def test_avail_8_today_counts_from_now_on():
    holds = [hold(4, at(11), at(12, 10))]

    assert standing_on(OWNED, holds, date(2026, 12, 12), at(12, 9)).available == 6
    assert standing_on(OWNED, holds, date(2026, 12, 12), at(12, 10)).available == OWNED


def test_avail_9_the_parts_always_add_up():
    standing = standing_at(
        20,
        [
            hold(6, at(10)),
            hold(5, at(10), kind=HoldKind.OUT),
            hold(2, at(10), kind=HoldKind.MISSING),
            hold(1, at(10), kind=HoldKind.BROKEN),
            hold(9, at(20)),
        ],
        at(12),
    )

    assert (standing.booked, standing.out, standing.gone) == (6, 5, 3)
    assert standing.available == 20 - 6 - 5 - 3
    assert standing.short == 0
    assert len(standing.held_by) == 4


def test_avail_9_below_zero_shows_none_available_and_how_many_are_short():
    standing = standing_at(OWNED, [hold(8, at(10)), hold(4, at(10))], at(12))

    assert (standing.available, standing.short, standing.left) == (0, 2, -2)


@pytest.mark.parametrize(
    ("owned", "held", "level"),
    [
        pytest.param(10, 0, "enough", id="all of them"),
        pytest.param(10, 8, "enough", id="exactly a fifth is not few"),
        pytest.param(10, 9, "low", id="under a fifth"),
        pytest.param(10, 10, "none", id="none left"),
        pytest.param(10, 12, "none", id="short"),
        pytest.param(0, 0, "none", id="none owned"),
    ],
)
def test_avail_10_few_left_is_under_a_fifth_and_none_left_is_0(owned, held, level):
    assert standing_at(owned, [hold(held, at(10))], at(12)).level == level


def test_avail_11_a_past_day_has_no_answer():
    with pytest.raises(ValueError, match="is past"):
        standing_on(OWNED, [], date(2026, 12, 11), at(12, 9))


def test_avail_11_a_row_of_days_leaves_the_past_ones_empty():
    days = days_from(OWNED, [hold(4, at(13), at(14))], date(2026, 12, 11), 4, at(12, 9))

    assert days[0] == Day(date(2026, 12, 11), None)
    assert [(day.date.day, day.standing.available) for day in days[1:]] == [
        (12, 10),
        (13, 6),
        (14, 10),
    ]


def test_avail_12_a_booking_never_competes_with_itself():
    holds = [hold(6, at(10), at(12), booking=OURS), hold(3, at(10), at(12))]

    assert available(holds, at(10), at(12)) == 1
    assert available(holds, at(10), at(12), without=OURS) == 7


def test_avail_12_its_own_missing_pieces_are_still_gone():
    holds = [hold(2, at(10), kind=HoldKind.MISSING, booking=OURS)]

    assert available(holds, at(12), at(13), without=OURS) == 8


# How short a trip is. It is Saturday 12 December, 10 in the morning.

NOW, LOADING, BACK = at(12, 10), at(12, 14), at(14, 11)


def look(holds, needed=6, loading_at=LOADING, back_at=BACK, now=NOW, **how):
    return look_at_trip(OWNED, holds, needed, loading_at, back_at, now, booking=OURS, **how)


def late_hold(pieces, back_at, booking=THEIRS):
    """A load that was due back on an earlier day, and is not counted."""
    return hold(pieces, back_at - timedelta(days=2), None, HoldKind.OUT, booking, back_at)


def due_today(pieces, back_at):
    """A load that was due back earlier today, and is not counted. It holds until midnight."""
    return hold(pieces, at(10), at(13), HoldKind.OUT, back_at=back_at)


def parts(look):
    due_today, late = (sum(load.pieces for load in some) for some in (look.due_today, look.late))
    return due_today, late, look.short_anyway


def test_avail_17_a_trip_with_enough_pieces_is_not_short():
    enough = look([hold(4, at(12), at(20))])

    assert (enough.short, parts(enough), enough.standing.available) == (0, (0, 0, 0), 6)


def test_avail_17_a_trip_is_short_at_its_busiest_moment():
    # Enough at the loading. The day after, another load takes some for some hours.
    busiest = look([hold(3, at(12), at(20)), hold(3, at(13, 9), at(13, 12))])

    assert (busiest.short, busiest.standing.available) == (2, 4)
    assert parts(busiest) == (0, 0, 2)


def test_avail_17_a_trip_is_never_short_by_more_than_it_needs():
    # Others hold more than there is, by themselves.
    assert look([hold(9, at(12), at(20)), hold(8, at(12), at(20))]).short == 6


def test_avail_12_the_own_pieces_never_make_a_trip_short():
    assert look([hold(6, at(12, 14), at(14, 11), booking=OURS)]).short == 0


def test_avail_12_a_trip_is_checked_from_now_on():
    # Its loading time passed at 8, and the pieces that were short then are back.
    earlier = [hold(9, at(12, 6), at(12, 9))]

    assert look(earlier, loading_at=at(12, 8)).short == 0
    assert look(earlier, loading_at=at(12, 8), now=at(12, 8)).short == 5


def test_avail_12_a_trip_that_is_over_is_never_short():
    over = look([hold(9, at(12), at(20))], loading_at=at(10), back_at=NOW)

    assert (over.short, parts(over)) == (0, (0, 0, 0))


def test_avail_19_what_a_late_load_holds_is_waited_for_and_the_rest_is_short():
    waits = look([late_hold(5, at(9, 11)), hold(4, at(12), at(20))])

    assert (waits.short, parts(waits)) == (5, (0, 5, 0))
    both = look([late_hold(5, at(9, 11)), hold(8, at(12), at(20))])
    assert (both.short, parts(both)) == (6, (0, 2, 4))


def test_avail_19_only_the_late_loads_that_are_needed_are_named_the_longest_late_first():
    older, newer = late_hold(5, at(8, 11)), late_hold(5, at(10, 11))

    assert [(load.hold, load.pieces) for load in look([newer, older]).late] == [
        (older, 5),
        (newer, 1),
    ]


def test_avail_19_a_load_due_back_earlier_today_is_a_plain_hand_over():
    waits = look([due_today(8, back_at=at(12, 9))])

    assert (waits.short, parts(waits)) == (4, (4, 0, 0))


def test_avail_19_only_the_loads_of_today_that_are_needed_are_named_the_first_one_first():
    first, second = due_today(3, back_at=at(12, 8)), due_today(5, back_at=at(12, 9))

    assert [(load.hold, load.pieces) for load in look([second, first]).due_today] == [
        (first, 3),
        (second, 1),
    ]


def test_avail_19_the_own_load_of_today_is_not_waited_for():
    own = hold(6, at(10), at(13), HoldKind.OUT, booking=OURS, back_at=at(12, 9))

    assert look([own, hold(8, at(12), at(20))]).due_today == ()


def test_avail_19_a_load_due_today_is_counted_before_a_late_one():
    # With today's load back, only one piece of the late one is still needed.
    waits = look([due_today(5, back_at=at(12, 9)), late_hold(5, at(9, 11))])

    assert (waits.short, parts(waits)) == (6, (5, 1, 0))


def test_avail_19_a_shortage_after_the_load_of_today_is_back_is_still_named():
    # Today's load is what the first hours wait for. Tomorrow another booking takes 6, and then
    # 2 are short whatever comes back today.
    later = hold(6, at(13, 9), at(20))

    waits = look([due_today(8, back_at=at(12, 9)), later])

    assert (waits.short, parts(waits)) == (4, (2, 0, 2))


def test_avail_13_what_is_short_anyway_is_held_at_its_own_busiest_moment():
    # Today's load makes the first hours the busiest. The 2 that are short whatever comes back are
    # held from tomorrow on, by another one.
    today, soon = due_today(8, back_at=at(12, 9)), hold(6, at(13, 9), at(20))
    late = late_hold(1, at(9, 11))

    waits = look([today, soon, late])

    assert parts(waits) == (2, 1, 2)
    assert waits.held_anyway_by == [late, soon]
    assert waits.held_by == [late, today, soon]


def test_avail_19_a_missing_piece_is_never_waited_for():
    gone = hold(6, at(10), None, HoldKind.MISSING, back_at=at(9))

    assert parts(look([gone])) == (0, 0, 2)


def test_avail_19_the_own_late_load_is_not_waited_for():
    assert look([late_hold(6, at(12, 9), booking=OURS)]).late == ()


def test_avail_17_only_the_pieces_that_have_not_left_can_be_short():
    # 6 of 8 have left, and others took more than there was.
    holds = [hold(7, at(12), at(20))]

    assert look(holds, needed=8).short == 5
    assert look(holds, needed=8, already_out=6).short == 2
    assert look(holds, needed=8, already_out=8).short == 0
    # Counted, so it needs nothing any more.
    assert look(holds, needed=0, already_out=8).short == 0


def test_avail_17_and_19_a_booking_is_red_when_it_is_short_or_waits_for_a_late_load():
    def is_red(*holds):
        return is_red_on_a_booking(OWNED, holds, NOW)

    waits = hold(6, LOADING, BACK)

    assert not is_red(waits)
    assert is_red(waits, late_hold(5, at(10, 11), booking=OURS))
    assert is_red(waits, hold(5, LOADING, BACK, booking=OURS))
    # What comes back later today is a plain hand-over, and a load alone needs nothing.
    assert not is_red(waits, replace(due_today(8, at(12, 9)), booking=OURS))
    assert not is_red(late_hold(OWNED + 1, at(10, 11)))
    # Home shows no event that is over (HOME-1).
    assert not is_red(replace(waits, event_is_over=True), late_hold(5, at(10, 11), booking=OURS))


def test_avail_17_a_second_trip_is_red_only_for_the_pieces_that_have_not_left():
    left = hold(8, at(10), BACK, HoldKind.OUT)
    second = replace(hold(3, at(10), BACK), booking_is_out=True)

    def is_red(owned):
        return is_red_on_a_booking(owned, [left, second], NOW)

    assert (is_red(11), is_red(10)) == (False, True)


def test_an_empty_stretch_answers_for_its_one_moment():
    # A load that is late already has a trip that ended before now.
    assert available([hold(4, at(10), at(12))], at(11), at(9)) == 6


def test_stock_9_booked_pieces_are_still_in_the_godown():
    holds = [
        hold(6, at(10)),
        hold(3, at(10), kind=HoldKind.OUT),
        hold(1, at(10), kind=HoldKind.MISSING),
    ]

    assert standing_at(OWNED, holds, at(12)).in_godown == 6


def test_stock_10_the_first_short_day_is_found_however_far_it_is():
    now = at(1)
    far = now + timedelta(days=200)
    holds = [hold(9, at(12), at(13)), hold(12, far, far + timedelta(days=1))]

    assert first_short_day(OWNED, holds, now) == ShortDay(timezone.localdate(far), 2)
    assert first_short_day(8, holds, now) == ShortDay(date(2026, 12, 12), 1)
    assert first_short_day(12, holds, now) is None


def test_stock_10_the_first_short_day_says_how_short_it_is_at_its_busiest():
    holds = [hold(11, at(12, 9), at(14)), hold(3, at(12, 18), at(14))]

    assert first_short_day(OWNED, holds, at(1)) == ShortDay(date(2026, 12, 12), 4)


def test_stock_10_a_day_that_is_short_now_is_today():
    assert first_short_day(OWNED, [hold(11, at(10))], at(12, 9)) == ShortDay(date(2026, 12, 12), 1)


def test_stock_10_a_shortage_that_is_over_is_not_named():
    assert first_short_day(OWNED, [hold(11, at(10), at(11))], at(12)) is None
