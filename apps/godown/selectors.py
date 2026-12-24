"""Reading the godown's work: what it does next, its timetable, and the loads that left
(docs/ARCHITECTURE.md).

The rules: docs/rules/godown.md.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import NamedTuple

from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.bookings.models import Booking, BookingLine, BorrowedItem, Status
from apps.bookings.selectors import ShownStatus, shown_status
from apps.godown.models import Out, OutLine
from apps.stock.availability import standing_at, start_of
from apps.stock.holds import holds_of
from apps.stock.models import Item
from apps.stock.selectors import pieces_owned

#: How many days the timetable shows, from today on (GODOWN-1).
DAYS_SHOWN = 8

# ---------------------------------------------------------------------------
# The loads that left


def outs_that_count(business, branch):
    """Every load that left, without those that were undone (GODOWN-9)."""
    return Out.objects.for_business(business).for_branch(branch).filter(undone_at=None)


def last_out(business, branch, booking):
    """The last load of a booking that left, or None. Only this one can be undone (GODOWN-9)."""
    outs = outs_that_count(business, branch).filter(booking=booking)
    return outs.select_related("made_by").order_by("-made_at", "-pk").first()


def find_out(business, branch, key):
    """A load that left, also one that was undone, or not found."""
    outs = Out.objects.for_business(business).for_branch(branch)
    return get_object_or_404(outs.select_related("made_by", "booking__customer"), pk=key)


def lines_of_out(business, branch, out):
    lines = OutLine.objects.for_business(business).for_branch(branch)
    return list(lines.filter(out=out).select_related("line__item", "borrowed").order_by("pk"))


def pieces_of_out(business, branch, out):
    """How many pieces really left with this load, borrowed ones too."""
    lines = OutLine.objects.for_business(business).for_branch(branch).filter(out=out)
    return lines.aggregate(loaded=Sum("loaded"))["loaded"] or 0


class MoreThanThere(NamedTuple):
    """An item of which more pieces are out than the system has."""

    item: Item
    pieces: int


def more_than_there(business, branch, out, now):
    """The items of a load of which fewer pieces were in the godown than were loaded, as the system
    counts them, each with how many (GODOWN-8). Their count in Stock is then wrong. It is asked
    after the save, with the load among what is out."""
    items = [line.line.item for line in lines_of_out(business, branch, out) if line.line]
    owned, holds = pieces_owned(business, branch, items), holds_of(business, branch, items, now)
    found = []
    for item in items:
        standing = standing_at(owned[item.pk], holds[item.pk], now)
        more = standing.out + standing.gone - standing.owned
        if more > 0:
            found.append(MoreThanThere(item, more))
    return found


# ---------------------------------------------------------------------------
# The next step


class Load(NamedTuple):
    """The pieces of one booking, borrowed ones too."""

    pieces: int
    pieces_out: int

    @property
    def waiting(self):
        return self.pieces - self.pieces_out


def loads_of(business, branch, bookings):
    """The load of each booking, by its key, with two queries however many bookings there are."""
    pieces, pieces_out = Counter(), Counter()
    keys = [booking.pk for booking in bookings]
    for rows in (
        BookingLine.objects.for_business(business).for_branch(branch),
        BorrowedItem.objects.for_business(business).for_branch(branch),
    ):
        sums = rows.filter(booking__in=keys).values_list("booking")
        for key, all_of_it, left in sums.annotate(all=Sum("pieces"), left=Sum("pieces_out")):
            pieces[key] += all_of_it
            pieces_out[key] += left
    return {key: Load(pieces[key], pieces_out[key]) for key in keys}


class Doing(StrEnum):
    """What the godown does with a booking."""

    MARK_OUT = "mark_out"
    RETURN_CHECK = "return_check"


@dataclass(frozen=True)
class NextStep:
    """What the godown does next with one booking. Every page asks here (next_steps())."""

    doing: Doing
    #: None for a second trip: it has no time of its own (GODOWN-11).
    due_at: datetime | None
    #: Whether its day has come. Home shows the step from then on (HOME-5).
    is_due: bool
    #: Since the day it was due (GODOWN-2). A second trip is never late.
    days_late: int
    #: Of the load that goes out, or that comes back.
    pieces: int
    is_second: bool = False


def next_steps(business, branch, bookings, now):
    """The next step of each booking, by its key, or None when the godown has nothing to do with it.
    The queries stay the same however many bookings there are."""
    loads = loads_of(business, branch, bookings)
    return {booking.pk: next_step(booking, loads[booking.pk], now) for booking in bookings}


def next_step(booking, load, now):
    days_late = booking.days_late(now)
    if booking.status == Status.BOOKED:
        return NextStep(
            Doing.MARK_OUT,
            due_at=booking.loading_at,
            is_due=_day_has_come(booking.loading_at, now),
            days_late=days_late,
            pieces=load.waiting,
        )
    if booking.status == Status.OUT and load.waiting:
        # Before the return check, which counts everything that left, together.
        return NextStep(
            Doing.MARK_OUT,
            due_at=None,
            is_due=True,
            days_late=0,
            pieces=load.waiting,
            is_second=True,
        )
    if booking.status == Status.OUT:
        return NextStep(
            Doing.RETURN_CHECK,
            due_at=booking.back_at,
            is_due=_day_has_come(booking.back_at, now),
            days_late=days_late,
            pieces=load.pieces_out,
        )
    return None


def _day_has_come(moment, now):
    return timezone.localdate(moment) <= timezone.localdate(now)


# ---------------------------------------------------------------------------
# The timetable


class Way(StrEnum):
    OUT = "out"
    BACK = "back"


@dataclass(frozen=True)
class Move:
    """One load of the timetable, going out or coming back."""

    booking: Booking
    way: Way
    #: None for a second trip, which goes out at any moment.
    at: datetime | None
    pieces: int
    days_late: int
    status: ShownStatus


@dataclass(frozen=True)
class TimetableDay:
    date: date
    #: Second trips first, then by the clock.
    moves: list

    @property
    def going_out(self):
        return sum(move.way == Way.OUT for move in self.moves)

    @property
    def coming_back(self):
        return sum(move.way == Way.BACK for move in self.moves)


@dataclass(frozen=True)
class Timetable:
    #: The longest late first.
    late: list
    #: Today and tomorrow, and every other day that has a load.
    days: list

    @property
    def today(self):
        return self.days[0]


def timetable(business, branch, now):
    """What is late first, then the loads of today and the 7 days after it (GODOWN-1)."""
    today = timezone.localdate(now)
    dates = [today + timedelta(days=n) for n in range(DAYS_SHOWN)]
    bookings = list(
        Booking.objects.for_business(business)
        .for_branch(branch)
        # A load that is Out can have left long before its loading time.
        .filter(
            Q(status=Status.OUT)
            | Q(status=Status.BOOKED, loading_at__lt=start_of(dates[-1] + timedelta(days=1)))
        )
        .select_related("customer", "venue")
    )
    loads = loads_of(business, branch, bookings)
    moves = [move for one in bookings for move in _moves_of(one, loads[one.pk], now)]
    on_day = {day: [] for day in dates}
    for move in moves:
        day = timezone.localdate(move.at or now)
        if not move.days_late and day in on_day:
            on_day[day].append(move)
    return Timetable(
        late=sorted((move for move in moves if move.days_late), key=_by_the_clock),
        days=[
            TimetableDay(day, sorted(found, key=_by_the_clock))
            for place, (day, found) in enumerate(on_day.items())
            if found or place < 2
        ],
    )


def _by_the_clock(move):
    return (move.at is not None, move.at, move.booking.number)


def _moves_of(booking, load, now):
    """The load that goes out, when it has not left, and the one that comes back. Only the step that
    comes next can be late (GODOWN-2)."""
    step = next_step(booking, load, now)
    if step.doing == Doing.MARK_OUT:
        to_load = ShownStatus(_("To load"), "brand")
        yield _move(booking, Way.OUT, step.due_at, step.pieces, step.days_late, to_load, now)
    is_out = booking.status == Status.OUT
    yield _move(
        booking,
        Way.BACK,
        booking.back_at,
        load.pieces_out if is_out else load.pieces,
        booking.days_late(now) if is_out else 0,
        ShownStatus(booking.get_status_display()),
        now,
    )


def _move(booking, way, at, pieces, days_late, status, now):
    if days_late:
        status = shown_status(booking, now, with_money=False)
    return Move(booking, way, at, pieces, days_late, status)
