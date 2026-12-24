"""What the bookings hold: the source this app adds to stock's list (ADR-0021).

Worked out from the bookings each time it is read, and stored nowhere, so it can never disagree
with them (AVAIL-7). The rules: docs/rules/availability.md.
"""

from datetime import timedelta

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from apps.bookings.models import HOLDING, BookingLine, Status, StatusChange
from apps.stock.availability import start_of
from apps.stock.holds import Hold, HoldKind


def booking_holds(business, branch, items, now):
    """What the bookings of this branch hold of these items, as it stands at this moment."""
    went_out = (
        StatusChange.objects.for_business(business)
        .for_branch(branch)
        .filter(booking=OuterRef("booking"), status=Status.OUT)
        .order_by("-made_at")
    )
    lines = (
        BookingLine.objects.for_business(business)
        .for_branch(branch)
        .filter(item__in=items, pieces__gt=0, booking__status__in=HOLDING)
        .select_related("booking__customer")
        .annotate(went_out_at=Subquery(went_out.values("made_at")[:1]))
    )
    return [hold for line in lines for hold in holds_of_line(line, line.went_out_at, now)]


def holds_of_line(line, went_out_at, now):
    """The holds of one line. On a booking that is Out, the pieces that left are out, and the ones
    that wait for a second trip are booked (AVAIL-9)."""
    booking = line.booking
    # A load that left holds its pieces from that moment, before or after its loading time
    # (AVAIL-5).
    starts = booking.loading_at if booking.status == Status.BOOKED else went_out_at
    kinds = ((HoldKind.OUT, line.pieces_out), (HoldKind.BOOKED, line.pieces - line.pieces_out))
    return [
        Hold(
            item=line.item_id,
            pieces=pieces,
            starts=starts,
            ends=held_until(booking.back_at, now),
            kind=kind,
            booking=booking.pk,
            number=booking.number,
            customer=booking.customer.name,
            event=booking.event,
            back_at=booking.back_at,
            days_late=booking.days_late(now),
            booking_is_out=booking.status == Status.OUT,
        )
        for kind, pieces in kinds
        if pieces
    ]


def held_until(back_at, now):
    """When a booking lets its pieces go: at its time back. When that has passed and nobody counted
    them, at the end of that day, and from the next day on never (AVAIL-4). None means never."""
    if now < back_at:
        return back_at
    day = timezone.localdate(back_at)
    return start_of(day + timedelta(days=1)) if day == timezone.localdate(now) else None
