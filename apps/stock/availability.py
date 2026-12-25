"""How many pieces are available over a stretch of time (docs/rules/availability.md, ADR-0013).

Plain functions with no database, so the hard part is tested on its own. They take the pieces
owned and the holds of one item (holds.py). A stretch runs from `start` until just before `end`.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from apps.stock.holds import GONE, Hold, HoldKind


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


@dataclass(frozen=True)
class LoadToCome:
    """A load that should be back by now, and how many of its pieces a trip needs."""

    hold: Hold
    pieces: int


@dataclass(frozen=True)
class TripLook:
    """How the pieces of one item stand for a trip that needs some of them. Every page and every
    check counts a shortage here, so they never disagree (AVAIL-17)."""

    needed: int
    #: How many of its pieces have left the godown already.
    already_out: int
    #: At the busiest moment of the trip, its own pieces left out (AVAIL-12).
    standing: Standing
    #: At the busiest moment once everything that should be back is back. It can be another moment.
    standing_all_back: Standing
    #: The pieces it cannot have as things stand now. With any, it cannot be booked (AVAIL-13).
    short: int
    # Where those pieces are (AVAIL-19). The three add up to `short`.
    #: The loads that were due back earlier today, each with its pieces, the first one first. A
    #: plain hand-over: they come any moment.
    due_today: tuple
    #: The late loads, each with its pieces, the longest late first.
    late: tuple
    #: Short even when everything comes back.
    short_anyway: int

    @property
    def free(self):
        """How many pieces it can have. Those that left with it already are no answer for the ones
        it still asks for, a second trip (GODOWN-11), so they do not count."""
        return max(self.standing.available - self.already_out, 0)

    @property
    def held_by(self):
        """What holds the pieces that are short, a load past its day first, because the way out is
        with that one (AVAIL-13). Both moments count: what is short now can wait for one load, and
        what is short anyway be held by another."""
        return _late_first([*self.standing.held_by, *self.standing_all_back.held_by])

    @property
    def held_anyway_by(self):
        """What holds the pieces that are short even when everything comes back, a load past its
        day first. A load due back earlier today is not in the way of those."""
        late = (hold for hold in self.standing.held_by if hold.is_past_its_day)
        return _late_first([*late, *self.standing_all_back.held_by])


def _late_first(holds):
    """Each hold once. Missing and broken pieces come last: no other booking can give them up."""
    return sorted(
        dict.fromkeys(holds),
        key=lambda hold: (not hold.is_past_its_day, hold.is_gone, hold.back_at, hold.number),
    )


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


def look_at_trip(owned, holds, needed, loading_at, back_at, now, *, already_out=0, booking=None):
    """How an item stands for a trip that needs some of its pieces, from now on: time that has
    passed asks for nothing, and a trip that is over is never short (AVAIL-12).

    `booking` is the key of the trip's own booking, whose pieces are left out. `already_out` is
    how many of its pieces have left: those it has, so only the others can be short.
    A load that is counted needs nothing any more, and then none is.
    """
    start = max(loading_at, now)

    def standing(some):
        return standing_over(owned, some, start, back_at, without=booking)

    def short_of(busiest):
        if back_at <= now:
            return 0
        return min(max(needed - busiest.available, 0), max(needed - already_out, 0))

    # Taken away one kind at a time. What the busiest moment is can change with it, so each count
    # looks at the whole trip again.
    others = [hold for hold in holds if hold.booking != booking]
    late = [hold for hold in others if hold.is_past_its_day]
    due_today = [hold for hold in others if hold.was_due_earlier_today]
    not_due = [hold for hold in holds if not hold.was_due_earlier_today]
    all_back = [hold for hold in not_due if not hold.is_past_its_day]
    as_it_is = standing(holds)
    # Mostly nothing is late, and then both are the same.
    once_back = standing(all_back) if len(all_back) < len(holds) else as_it_is
    short = short_of(as_it_is)
    after_today = short_of(standing(not_due)) if short else 0
    short_anyway = short_of(once_back) if after_today else 0
    return TripLook(
        needed=needed,
        already_out=already_out,
        standing=as_it_is,
        standing_all_back=once_back,
        short=short,
        due_today=_shared_over(due_today, short - after_today),
        late=_shared_over(late, after_today - short_anyway),
        short_anyway=short_anyway,
    )


def is_red_on_a_booking(owned, holds, now):
    """Whether a booking of this item is short in red, as Home shows it on its event: short but for
    what a load due back earlier today holds, which is a plain hand-over (AVAIL-19). An event that
    is over is not on Home any more."""
    for waiting in holds:
        if waiting.kind is not HoldKind.BOOKED or waiting.event_is_over:
            continue
        out = sum(
            hold.pieces
            for hold in holds
            if hold.booking == waiting.booking and hold.kind is HoldKind.OUT
        )
        look = look_at_trip(
            owned,
            holds,
            out + waiting.pieces,
            # A second trip leaves at any moment (GODOWN-11).
            now if waiting.booking_is_out else waiting.starts,
            waiting.back_at,
            now,
            already_out=out,
            booking=waiting.booking,
        )
        if look.late or look.short_anyway:
            return True
    return False


def _shared_over(loads, pieces):
    """The loads that these pieces come from, the one that was due first before the others."""
    found = []
    for hold in sorted(loads, key=lambda hold: hold.back_at):
        taken = min(pieces, hold.pieces)
        if taken:
            found.append(LoadToCome(hold, taken))
            pieces -= taken
    return tuple(found)


def standing_on(owned, holds, day, now):
    """How the pieces stand on a day, at its busiest moment. Today counts from now on
    (AVAIL-8), and a past day has no answer (AVAIL-11)."""
    if day < timezone.localdate(now):
        raise ValueError(f"{day} is past: availability is about what can still be promised.")
    end = start_of(day + timedelta(days=1))
    return standing_over(owned, holds, max(start_of(day), now), end)


def short_but_for_today(owned, holds, day, now):
    """How many pieces are short on a day in red: all but those that a load holds which was due back
    earlier today and is not counted yet. They come any moment, so they are a plain hand-over, as on
    the booking that waits for them (AVAIL-19). That load holds them only until today ends."""
    not_due = [hold for hold in holds if not hold.was_due_earlier_today]
    return standing_on(owned, not_due, day, now).short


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


def start_of(day):
    """Midnight in India time."""
    return timezone.make_aware(datetime.combine(day, time.min))
