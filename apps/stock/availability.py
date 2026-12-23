"""How many pieces are available over a stretch of time (docs/rules/availability.md, ADR-0013).

Plain functions with no database, so the hard part is tested on its own. They take the pieces
owned and the holds of one item (holds.py). A stretch runs from `start` until just before `end`.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from apps.stock.holds import GONE, HoldKind


@dataclass(frozen=True)
class Standing:
    """How the pieces of one item stand at one moment. The parts always add up: owned, less
    booked, less out, less gone, gives what is left (AVAIL-9)."""

    owned: int
    booked: int
    out: int
    #: Missing or broken.
    gone: int
    held_by: tuple

    @property
    def left(self):
        """Below 0 when more pieces are held than owned."""
        return self.owned - self.booked - self.out - self.gone

    @property
    def available(self):
        return max(self.left, 0)

    @property
    def short(self):
        """How many pieces are short, or 0."""
        return max(-self.left, 0)

    @property
    def in_godown(self):
        """The pieces that are really there, booked for later or not (STOCK-9)."""
        return max(self.owned - self.out - self.gone, 0)

    @property
    def level(self):
        """none, low (under a fifth of the pieces owned) or enough (AVAIL-10)."""
        if self.left <= 0:
            return "none"
        return "low" if self.left * 5 < self.owned else "enough"


@dataclass(frozen=True)
class Day:
    """One day of an item. A past day has no standing (AVAIL-11)."""

    date: date
    standing: Standing | None


@dataclass(frozen=True)
class ShortDay:
    """A day that is short, and by how many pieces."""

    date: date
    pieces: int


def standing_at(owned, holds, moment):
    """How the pieces stand at one moment."""
    held_by = tuple(hold for hold in holds if _is_held(hold, moment))
    pieces = Counter()
    for hold in held_by:
        pieces[hold.kind] += hold.pieces
    return Standing(
        owned=owned,
        booked=pieces[HoldKind.BOOKED],
        out=pieces[HoldKind.OUT],
        gone=sum(pieces[kind] for kind in GONE),
        held_by=held_by,
    )


def standing_over(owned, holds, start, end, *, without=None):
    """How the pieces stand at the busiest moment of a stretch, the first one if there are
    more (AVAIL-1). `start` itself always counts, even when `end` is not after it.

    `without` is the key of a booking whose own pieces are left out, so it never competes with
    itself (AVAIL-12). Its missing and broken pieces are gone for everyone, so they stay.
    """
    holds = [hold for hold in holds if hold.booking != without or hold.kind in GONE]
    # What is held rises only when a hold starts, so no other moment needs a look.
    moments = sorted({start} | {hold.starts for hold in holds if start < hold.starts < end})
    return min((standing_at(owned, holds, moment) for moment in moments), key=lambda s: s.left)


def standing_on(owned, holds, day, now):
    """How the pieces stand on a day, at its busiest moment. Today counts from now on
    (AVAIL-8), and a past day has no answer (AVAIL-11)."""
    if day < timezone.localdate(now):
        raise ValueError(f"{day} is past: availability is about what can still be promised.")
    end = _start_of(day + timedelta(days=1))
    return standing_over(owned, holds, max(_start_of(day), now), end)


def days_from(owned, holds, first, count, now):
    """An item's days in a row, from `first`."""
    today = timezone.localdate(now)
    days = (first + timedelta(days=n) for n in range(count))
    return [Day(day, standing_on(owned, holds, day, now) if day >= today else None) for day in days]


def first_short_day(owned, holds, now):
    """The first day from now on that is short, and by how many, or None (STOCK-10)."""
    moments = sorted({now} | {hold.starts for hold in holds if hold.starts > now})
    for moment in moments:
        if standing_at(owned, holds, moment).short:
            day = timezone.localdate(moment)
            return ShortDay(day, standing_on(owned, holds, day, now).short)
    return None


def _is_held(hold, moment):
    # Until just before its end: a load back at 11:00 and one leaving at 11:00 share the same
    # pieces (AVAIL-2).
    return hold.starts <= moment and (hold.ends is None or moment < hold.ends)


def _start_of(day):
    """Midnight in India time."""
    return timezone.make_aware(datetime.combine(day, time.min))
