"""What the bookings hold: the source this app adds to stock's list (ADR-0021).

Worked out from the bookings each time it is read, and stored nowhere, so it can never disagree
with them (AVAIL-7). The rules: docs/rules/availability.md.
"""

from collections import defaultdict
from datetime import timedelta

from django.db.models import Prefetch
from django.utils import timezone

from apps.bookings.models import HOLDING, Booking, BookingLine, Status
from apps.bookings.selectors import when_it_became
from apps.stock.availability import start_of
from apps.stock.holds import Hold, HoldKind


def booking_holds(business, branch, items, now):
    """What the bookings of this branch hold of these items, as it stands at this moment.

    A booking has many lines, so it is read in a query of its own, and how long it holds is worked
    out once for all of them. Every page with a list of items asks here, and a booking read again
    with each of its lines would be the slowest part of those pages.
    """
    bookings = (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .select_related("customer")
        .annotate(went_out_at=when_it_became(business, branch, Status.OUT))
    )
    lines = (
        BookingLine.objects.for_business(business)
        .for_branch(branch)
        .filter(item__in=items, pieces__gt=0, booking__status__in=HOLDING)
        .prefetch_related(Prefetch("booking", bookings))
    )
    by_booking = defaultdict(list)
    for line in lines:
        by_booking[line.booking].append(line)
    return [
        hold
        for booking, its_lines in by_booking.items()
        # One that was cancelled or counted between the two queries holds nothing any more.
        if booking.status in HOLDING
        for hold in holds_of_booking(booking, its_lines, booking.went_out_at, now)
    ]


def holds_of_booking(booking, lines, went_out_at, now):
    """The holds of some lines of a booking. When it is Out, the pieces that left are out, and the
    ones that wait for a second trip are booked (AVAIL-9)."""
    of_them_all = {
        # A load that left holds its pieces from that moment, before or after its loading time
        # (AVAIL-5).
        "starts": booking.loading_at if booking.status == Status.BOOKED else went_out_at,
        "ends": held_until(booking.back_at, now),
        "booking": booking.pk,
        "number": booking.number,
        "customer": booking.customer.name,
        "event": booking.event,
        "back_at": booking.back_at,
        "days_late": booking.days_late(now),
        "booking_is_out": booking.status == Status.OUT,
        "event_is_over": booking.last_day < timezone.localdate(now),
    }
    return [
        Hold(item=line.item_id, pieces=pieces, kind=kind, **of_them_all)
        for line in lines
        for kind, pieces in (
            (HoldKind.OUT, line.pieces_out),
            (HoldKind.BOOKED, line.pieces - line.pieces_out),
        )
        if pieces
    ]


def held_until(back_at, now):
    """When a booking lets its pieces go: at its time back. When that has passed and nobody counted
    them, at the end of that day, and from the next day on never (AVAIL-4). None means never."""
    if now < back_at:
        return back_at
    day = timezone.localdate(back_at)
    return start_of(day + timedelta(days=1)) if day == timezone.localdate(now) else None
