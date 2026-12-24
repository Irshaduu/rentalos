"""Hand-overs: which booking waits for pieces that come back from another one (AVAIL-18).

Worked out from what holds an item, with no database, and typed by nobody. It says only where the
pieces come from and when. How many are short is counted in one place, over the whole trip
(look_at_trip in apps/stock/availability.py): here only the moment before a load counts.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from apps.stock.holds import GONE, Hold, HoldKind

#: Pieces back longer than this before a loading are simply in the godown.
NEAR = timedelta(days=2)


@dataclass(frozen=True)
class HandOver:
    """Pieces of one item that come back from one booking and go out to another soon after."""

    item: uuid.UUID
    pieces: int
    given_by: Hold
    taken_by: Hold


def hand_overs(owned, holds, now):
    """The hand-overs of one item, from everything that holds it at this moment.

    A return is needed when the load could not leave in full without it. Loads and returns are
    taken in the order of the clock, so two loads never wait for the same pieces. One that nobody
    marked Out leaves now at the earliest, and one whose trip is over leaves no more.

    A load past its day is no return: nobody knows when it comes, and it shows as waited for in
    the shortage (AVAIL-19). One that was due back earlier today still counts, at its time.
    When it leaves a booking short, its page names it there instead (look_at_bookings).
    """
    loads = sorted(
        (hold for hold in holds if hold.kind is HoldKind.BOOKED),
        key=lambda hold: (hold.starts, hold.number),
    )
    returns = sorted(
        (hold for hold in holds if hold.kind not in GONE and not hold.is_past_its_day),
        key=lambda hold: (hold.back_at, hold.number),
    )
    not_here = sum(hold.pieces for hold in holds if hold.kind is not HoldKind.BOOKED)
    in_godown = owned - not_here
    found = []
    for load in loads:
        if now < load.back_at:
            found += _handed_to(load, in_godown, returns, max(load.starts, now))
        in_godown -= load.pieces
    return found


def _handed_to(load, in_godown, returns, leaves_at):
    """What this load waits for. `in_godown` counts no return yet, and every load before it."""
    # Back at 11:00 and out at 11:00 share the same pieces (AVAIL-2).
    before = [hold for hold in returns if hold.back_at <= leaves_at]
    near = [hold for hold in before if leaves_at - hold.back_at <= NEAR]
    there = in_godown + sum(hold.pieces for hold in before) - sum(hold.pieces for hold in near)
    found = []
    for back in near:
        had = _had(there, load)
        there += back.pieces
        if needed := _had(there, load) - had:
            found.append(HandOver(load.item, needed, given_by=back, taken_by=load))
    return found


def _had(there, load):
    """How many of its pieces a load can have, with this many in the godown."""
    return min(max(there, 0), load.pieces)
