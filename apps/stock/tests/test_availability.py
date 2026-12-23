"""What is available over a stretch of time, on made-up holds (docs/rules/availability.md).

No database here. The holds of real bookings come with the bookings.
"""

import itertools
import uuid
from datetime import date, datetime, timedelta

import pytest
from django.utils import timezone

from apps.stock.availability import (
    Day,
    ShortDay,
    days_from,
    first_short_day,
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


def hold(pieces, starts, ends=None, kind=HoldKind.BOOKED, booking=THEIRS):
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
