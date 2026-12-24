"""What real bookings hold of an item (docs/rules/availability.md, apps/bookings/holds.py).

It is Saturday 12 December 2026, 10 in the morning, unless a test says another moment.
"""

import itertools
import random
import uuid
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.bookings.holds import held_until, holds_of_booking
from apps.bookings.models import HOLDING, Booking, BookingLine, Status, StatusChange
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import BookingFactory, BookingLineFactory, move_to
from apps.businesses.tests.factories import BranchFactory
from apps.customers.models import Customer
from apps.stock.availability import look_at_trip, standing_on, standing_over
from apps.stock.holds import HoldKind, holds_of
from apps.stock.selectors import pieces_owned

pytestmark = pytest.mark.django_db


def held(office, item, now=NOW):
    return holds_of(*office.place, [item], now)[item.pk]


def free(office, item, start, end, now=NOW):
    owned = pieces_owned(*office.place, [item])[item.pk]
    return standing_over(owned, held(office, item, now), start, end).available


def test_avail_2_a_booking_holds_its_pieces_from_its_loading_until_just_before_its_time_back(
    office,
):
    dish = office.item(10)
    booking = office.trip({dish: 8}, at(15, 14), at(17, 11))

    (hold,) = held(office, dish)

    assert (hold.item, hold.pieces, hold.kind) == (dish.pk, 8, HoldKind.BOOKED)
    assert (hold.starts, hold.ends, hold.back_at) == (at(15, 14), at(17, 11), at(17, 11))
    assert (hold.booking, hold.number, hold.days_late) == (booking.pk, booking.number, 0)
    assert (hold.customer, hold.event) == (office.customer.name, "Wedding")
    assert free(office, dish, at(12, 10), at(15, 14)) == 10
    assert free(office, dish, at(15, 13), at(15, 14, 1)) == 2
    assert free(office, dish, at(17, 10, 59), at(17, 12)) == 2
    assert free(office, dish, at(17, 11), at(20)) == 10


def test_avail_2_back_at_11_and_out_at_11_share_the_same_pieces(office):
    dish = office.item(10)
    office.trip({dish: 8}, at(15, 14), at(17, 11))

    # The same day, the same pieces.
    second = office.trip({dish: 8}, at(17, 11), at(19, 11))

    assert second.status == Status.BOOKED
    assert free(office, dish, at(15), at(20)) == 2


@pytest.mark.parametrize("status", [Status.ESTIMATE, Status.CANCELLED, Status.BACK, Status.BILLED])
def test_avail_3_an_estimate_a_cancelled_a_counted_and_a_billed_booking_hold_nothing(
    office, status
):
    booking = BookingFactory(branch=office.branch, status=status)
    line = BookingLineFactory(branch=office.branch, booking=booking)

    assert held(office, line.item) == []


def test_avail_3_every_status_either_holds_or_does_not():
    assert set(HOLDING) == {Status.BOOKED, Status.OUT}
    assert set(Status) - set(HOLDING) == {
        Status.ESTIMATE,
        Status.CANCELLED,
        Status.BACK,
        Status.BILLED,
    }


@pytest.mark.parametrize(
    ("now", "until"),
    [
        pytest.param(at(12, 10, 59), at(12, 11), id="a minute before its time"),
        pytest.param(at(12, 11), at(13), id="at its time: until the day ends"),
        pytest.param(at(12, 23, 59), at(13), id="the last minute of its day"),
        pytest.param(at(13), None, id="from the next day on: with no end"),
        pytest.param(at(20), None, id="a week later"),
    ],
)
def test_avail_4_a_load_that_is_not_counted_holds_its_pieces_past_its_time(now, until):
    assert held_until(at(12, 11), now) == until


def test_avail_4_a_late_load_never_frees_a_piece(office):
    dish = office.item(10)
    office.out({dish: 8}, at(8, 14), at(10, 11))

    (hold,) = held(office, dish)

    assert (hold.kind, hold.ends, hold.back_at, hold.days_late) == (
        HoldKind.OUT,
        None,
        at(10, 11),
        2,
    )
    assert free(office, dish, at(300), at(301)) == 2


def test_avail_4_a_load_being_unloaded_never_turns_another_day_red(office):
    dish = office.item(10)
    office.out({dish: 8}, at(10, 14), at(12, 9))

    assert free(office, dish, at(12, 10), at(13)) == 2
    assert free(office, dish, at(13), at(14)) == 10


def test_avail_4_a_booking_that_nobody_marked_out_holds_too(office):
    dish = office.item(10)
    office.trip({dish: 8}, at(8, 14), at(10, 11), now=at(8, 9))

    (hold,) = held(office, dish)

    # Four days since it was due to leave.
    assert (hold.kind, hold.ends, hold.days_late) == (HoldKind.BOOKED, None, 4)
    assert free(office, dish, at(300), at(301)) == 2


def test_avail_5_a_booking_that_is_out_holds_its_pieces_from_the_moment_it_left(office):
    dish = office.item(10)
    # Planned for 2 in the afternoon, and gone at 9 in the morning.
    booking = office.trip({dish: 8}, at(12, 14), at(14, 11), now=at(12, 8))
    move_to(booking, Status.OUT, at(12, 9))

    (hold,) = held(office, dish)

    assert (hold.kind, hold.starts) == (HoldKind.OUT, at(12, 9))
    assert free(office, dish, at(12, 10), at(12, 11)) == 2


def test_avail_7_what_is_available_changes_with_the_bookings_and_is_stored_nowhere(office):
    dish = office.item(10)
    booking = office.booked({dish: 8}, day=20)
    assert free(office, dish, at(20), at(21)) == 2

    office.cancel(booking)

    assert free(office, dish, at(20), at(21)) == 10
    columns = {column.name for model in (Booking, BookingLine) for column in model._meta.fields}
    assert not [name for name in columns if "available" in name or "free" in name]


def test_avail_8_a_day_shows_its_busiest_moment(office):
    dish = office.item(10)
    # Back in the morning, and more leave in the evening.
    office.trip({dish: 3}, at(14, 14), at(15, 11))
    office.trip({dish: 7}, at(15, 18), at(16, 11))
    holds = held(office, dish)

    assert standing_on(10, holds, on(15), NOW).available == 3
    assert standing_on(10, holds, on(14), NOW).available == 7


def test_avail_9_only_the_pieces_that_left_count_as_out(office):
    dish = office.item(10)
    booking = office.out({dish: 6}, at(12, 9), at(14, 11))
    # Two more wait for a second trip.
    line = BookingLine.objects.for_business(office.business).get(booking=booking)
    line.pieces = 8
    line.save()

    standing = standing_on(10, held(office, dish), on(12), NOW)

    assert (standing.owned, standing.booked, standing.out, standing.available) == (10, 2, 6, 2)


def test_avail_9_the_parts_always_add_up(office):
    dish = office.item(10)
    office.out({dish: 3}, at(11, 14), at(14, 11))
    office.trip({dish: 4}, at(12, 14), at(14, 11))

    standing = standing_on(10, held(office, dish), on(12), NOW)

    assert (standing.booked, standing.out, standing.gone, standing.available) == (4, 3, 0, 3)
    assert standing.booked + standing.out + standing.gone + standing.available == 10


def test_a_line_taken_off_and_a_booking_of_another_branch_hold_nothing(office):
    dish = office.item(10)
    BookingLineFactory(
        branch=office.branch,
        booking=BookingFactory(branch=office.branch, status=Status.BOOKED),
        item=dish,
        pieces=0,
    )
    elsewhere = BranchFactory(business=office.business)
    BookingLineFactory(
        branch=elsewhere,
        booking=BookingFactory(branch=elsewhere, status=Status.BOOKED),
        item=dish,
    )

    assert held(office, dish) == []


def test_however_many_bookings_there_are_the_holds_take_the_same_queries(
    office, django_assert_num_queries
):
    items = [office.item(100) for _ in range(3)]
    for day in range(14, 20):
        office.booked({item: 5 for item in items}, day)
    office.out({items[0]: 5}, at(11, 14), at(13, 11))

    # The lines, their bookings, and what is missing or broken.
    with django_assert_num_queries(3):
        found = holds_of(*office.place, items, NOW)

    assert [len(found[item.pk]) for item in items] == [7, 6, 6]


def test_book_20_a_booking_cancelled_while_a_page_reads_it_holds_nothing(office):
    """Its lines are read, then somebody cancels it, and then the booking itself is read."""
    dish = office.item(10)
    booking = office.booked({dish: 8})
    waiting = [booking]

    def cancel_in_between(execute, sql, params, many, context):
        found = execute(sql, params, many, context)
        if waiting and 'FROM "bookings_bookingline"' in sql:
            office.cancel(waiting.pop())
        return found

    with connection.execute_wrapper(cancel_in_between):
        assert held(office, dish) == []

    assert waiting == []


# A slow and simple count beside the quick one


def by_the_rules(booking, left_at, pieces, moment, now):
    """How many pieces a booking holds at a moment, read straight from the rules."""
    if booking.status not in (Status.BOOKED, Status.OUT):
        return 0
    starts = left_at if booking.status == Status.OUT else booking.loading_at
    if moment < starts:
        return 0
    if moment < booking.back_at:
        return pieces
    if now < booking.back_at:
        return 0
    # Its time has passed, and nobody counted it.
    is_its_day = (now - at(1)).days == (booking.back_at - at(1)).days
    if is_its_day:
        return pieces if (moment - at(1)).days == (now - at(1)).days else 0
    return pieces


def random_bookings(pick, now):
    """Bookings on two days around now, in every status: each with when it left and its pieces,
    and all that they hold."""
    holds, bookings = [], []
    for number in range(pick.randrange(1, 9)):
        loading_at = at(10) + timedelta(minutes=pick.randrange(48 * 60))
        back_at = loading_at + timedelta(minutes=pick.randrange(2, 30 * 60))
        status = pick.choice([Status.BOOKED, Status.BOOKED, Status.OUT, *Status])
        # A load can only have left before now.
        left_at = min(loading_at, now) - timedelta(minutes=pick.randrange(120))
        booking = Booking(
            id=uuid.UUID(int=number + 1),
            number=number,
            status=status,
            loading_at=loading_at,
            back_at=back_at,
            last_day=timezone.localdate(back_at),
            customer=Customer(name="Sample Events"),
        )
        pieces = pick.randrange(1, 8)
        line = BookingLine(
            booking=booking,
            item_id=uuid.uuid7(),
            pieces=pieces,
            pieces_out=pieces if status == Status.OUT else 0,
        )
        bookings.append((booking, left_at, pieces))
        if status in HOLDING:
            holds += holds_of_booking(booking, [line], left_at, now)
    return bookings, holds


@pytest.mark.parametrize("seed", range(40))
def test_avail_1_random_bookings_are_counted_like_a_slow_count_of_every_minute(seed):
    """The quick answer against a count of each minute of random stretches."""
    pick = random.Random(seed)  # noqa: S311
    now = at(11, 6) + timedelta(minutes=pick.randrange(24 * 60))
    owned = 20
    bookings, holds = random_bookings(pick, now)

    for _stretch in range(3):
        start = now + timedelta(minutes=pick.randrange(30 * 60))
        minutes = pick.randrange(1, 20 * 60)
        slow = min(
            owned
            - sum(
                by_the_rules(booking, left_at, pieces, start + timedelta(minutes=n), now)
                for booking, left_at, pieces in bookings
            )
            for n in range(minutes)
        )
        quick = standing_over(owned, holds, start, start + timedelta(minutes=minutes))

        assert quick.left == slow, (seed, start, minutes)
        assert quick.left == owned - quick.booked - quick.out - quick.gone


@pytest.mark.parametrize("seed", range(40))
def test_avail_17_and_19_a_random_trip_is_short_like_a_slow_count_of_every_minute(seed):
    """How short each trip is, and how much of that is still short when everything comes back."""
    pick = random.Random(seed)  # noqa: S311
    now = at(11, 6) + timedelta(minutes=pick.randrange(24 * 60))
    owned = 12
    bookings, holds = random_bookings(pick, now)

    def slow_short(booking, needed, others):
        start = max(booking.loading_at, now)
        minutes = max((booking.back_at - start) // timedelta(minutes=1), 0)
        short = 0
        for n in range(minutes):
            moment = start + timedelta(minutes=n)
            held = sum(by_the_rules(*other, moment, now) for other in others)
            short = max(short, needed - max(owned - held, 0))
        return short

    for booking, _left_at, needed in bookings:
        if booking.status != Status.BOOKED:
            continue
        look = look_at_trip(
            owned, holds, needed, booking.loading_at, booking.back_at, now, booking=booking.pk
        )
        others = [other for other in bookings if other[0] is not booking]
        in_time = [other for other in others if now < other[0].back_at]

        assert look.short == slow_short(booking, needed, others), (seed, booking.number)
        assert look.short_anyway == slow_short(booking, needed, in_time), (seed, booking.number)
        to_come = [*look.due_today, *look.late]
        assert sum(load.pieces for load in to_come) + look.short_anyway == look.short
        assert all(0 < load.pieces <= load.hold.pieces for load in to_come)
        assert all(load.hold.days_late for load in look.late)
        assert all(load.hold.was_due_earlier_today for load in look.due_today)


def test_avail_5_the_last_time_it_left_counts_when_a_wrong_mark_was_undone(office):
    dish = office.item(10)
    booking = office.out({dish: 8}, at(12, 7), at(14, 11))
    for status, made_at in ((Status.BOOKED, at(12, 8)), (Status.OUT, at(12, 9))):
        move_to(booking, status, made_at)

    (hold,) = held(office, dish)

    changes = StatusChange.objects.for_business(office.business).for_branch(office.branch)
    left = changes.filter(status=Status.OUT).values_list("made_at", flat=True)
    assert sorted(left) == [at(12, 7), at(12, 9)]
    assert hold.starts == at(12, 9)


def test_every_pair_of_trips_shares_a_piece_only_when_they_never_meet(office):
    """Two trips over a short line of hours, each start against each end."""
    dish = office.item(1)
    hours = range(4)
    trips = [(start, end) for start, end in itertools.combinations(hours, 2)]
    for (start, end), (other_start, other_end) in itertools.product(trips, trips):
        first = office.trip({dish: 1}, at(20, start), at(20, end))
        meets = start < other_end and other_start < end

        second = office.make(
            {dish: 1},
            first_day=on(20),
            loading_at=at(20, other_start),
            setup_at=at(20, other_start, 30),
            back_at=at(20, other_end),
        )

        assert bool(office.look(second).short) == meets, (start, end, other_start, other_end)
        office.cancel(first)
