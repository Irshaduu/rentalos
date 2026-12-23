"""What holds pieces, so nobody else can have them (ADR-0021).

Stock owns the question; the apps above it own the answers. Each adds one function to
hold_sources from the ready() of its apps.py. A function takes the business, the branch and
the items, and gives back Holds, with one query. It only reads. No app adds one yet, so
everything owned is available.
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


hold_sources = Sources()


def holds_of(business, branch, items):
    """Everything that holds pieces of these items in this branch, by the key of the item."""
    by_item = defaultdict(list)
    for source in hold_sources:
        for hold in source(business, branch, items):
            by_item[hold.item].append(hold)
    return by_item
