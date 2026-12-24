"""What holds pieces, so nobody else can have them (ADR-0021).

Stock owns the question; the apps above it own the answers. Each adds one function to
hold_sources from the ready() of its apps.py. A function takes the business, the branch, the
items and the moment to answer for, and gives back Holds, with the same few queries
however many there are. It only reads.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from apps.core.sources import Sources


class HoldKind(StrEnum):
    """Why pieces are held."""

    BOOKED = "booked"
    OUT = "out"
    MISSING = "missing"
    BROKEN = "broken"


#: Pieces that did not come back whole. They are held with no end (AVAIL-6).
GONE = (HoldKind.MISSING, HoldKind.BROKEN)


@dataclass(frozen=True)
class Hold:
    """Pieces of one item that nobody else can have from `starts` until just before `ends`.

    No end means until something is counted, recovered or charged. The booking comes in words,
    because stock cannot read a booking.
    """

    item: uuid.UUID
    pieces: int
    starts: datetime
    ends: datetime | None
    kind: HoldKind
    booking: uuid.UUID
    number: int
    customer: str
    event: str
    #: When the booking's pieces are due back. A hold that goes on past it still says when.
    back_at: datetime
    #: How many days the booking's load is late, or 0 (Booking.days_late).
    days_late: int = 0
    #: Whether the booking is Out. Pieces of it that are only booked then wait for a second trip.
    booking_is_out: bool = False
    #: Whether the last day of the booking's event has passed. Home then shows it no more (HOME-1).
    event_is_over: bool = False

    @property
    def is_gone(self):
        return self.kind in GONE

    @property
    def is_past_its_day(self):
        """Not counted on the day it was due back, so it holds with no end (AVAIL-4)."""
        return not self.is_gone and self.ends is None

    @property
    def was_due_earlier_today(self):
        """Its time back has passed and it is not counted yet, so it holds until the day ends
        (AVAIL-4)."""
        return self.ends is not None and self.back_at < self.ends


hold_sources = Sources()


def holds_of(business, branch, items, now):
    """Everything that holds pieces of these items in this branch, by the key of the item, as it
    stands at the moment `now`: a load that is late by then holds its pieces with no end."""
    by_item = defaultdict(list)
    for source in hold_sources:
        for hold in source(business, branch, items, now):
            by_item[hold.item].append(hold)
    return by_item
