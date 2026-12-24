"""Reading across every part, for the pages of home (docs/ARCHITECTURE.md). The rules:
docs/rules/bookings.md, Home."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import groupby

from django.db.models import Case, F, Q, When
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.bookings.models import HOLDING, Booking, Status
from apps.bookings.selectors import (
    BookingLook,
    ShownStatus,
    look_at_bookings,
    shown_status,
    when_it_became,
)
from apps.stock.availability import start_of

#: From this many events on, a day has the darkest gold.
BUSIEST = 5

#: A day of the calendar counts no event of these (HOME-3).
NOT_AN_EVENT = (Status.ESTIMATE, Status.CANCELLED)

#: How far Home's calendar goes, to each side (HOME-7).
MONTHS_EACH_WAY = 6

#: The coming events are loaded in parts this long (HOME-2).
PART = timedelta(days=14)

#: An event this many days away has its date at each stop of its card (EventCard.is_far).
FAR = 6

A_DAY = timedelta(days=1)

# ---------------------------------------------------------------------------
# The calendar


@dataclass(frozen=True)
class CalendarDay:
    date: date
    #: A day of the month before or after. It only fills its week.
    is_outside: bool
    is_past: bool
    is_today: bool
    #: How many events are on it, or how many loads.
    count: int

    @property
    def heat(self):
        """How dark its gold is, from 0. A past day is plain (HOME-4, HOME-7)."""
        return 0 if self.is_past else min(self.count, BUSIEST)


@dataclass(frozen=True)
class MonthCalendar:
    """One month at a glance, in whole weeks from a Monday (HOME-7)."""

    #: Its first day.
    month: date
    days: list
    #: The first day of the months beside it. None where the calendar ends.
    before: date | None
    after: date | None
    is_now: bool
    #: Whether its days count loads in the place of events.
    counts_loads: bool


def month_calendar(business, branch, month, *, now, first, last, of_loads=False):
    """The month of this day with its events, or the nearest one from the month of the day `first`
    to the month of the day `last`. With `of_loads` its days count the loads that go out or come
    back, from today on."""
    today = timezone.localdate(now)
    first, last = first.replace(day=1), last.replace(day=1)
    month = min(max(month.replace(day=1), first), last)
    before, after = month_away(month, -1), month_away(month, 1)

    monday = month - timedelta(days=month.weekday())
    weeks = -(-(after - monday).days // 7)
    days = [monday + timedelta(days=n) for n in range(weeks * 7)]
    if of_loads:
        loads = loads_by_day(business, branch, max(days[0], today), days[-1])
        counts = Counter({day: len(on_it) for day, on_it in loads.items()})
    else:
        counts = events_by_day(business, branch, days[0], days[-1])
    return MonthCalendar(
        month=month,
        days=[
            CalendarDay(
                day,
                is_outside=day.replace(day=1) != month,
                is_past=day < today,
                is_today=day == today,
                count=counts[day],
            )
            for day in days
        ],
        before=before if before >= first else None,
        after=after if after <= last else None,
        is_now=month == today.replace(day=1),
        counts_loads=of_loads,
    )


def events_by_day(business, branch, first, last):
    """How many events are on each day from `first` to `last`. One over several days counts on each
    of them (HOME-3)."""
    counts = Counter()
    events = _events_between(business, branch, first, last)
    for first_day, last_day in events.values_list("first_day", "last_day"):
        begins, ends = max(first_day, first), min(last_day, last)
        counts.update(begins + timedelta(days=n) for n in range((ends - begins).days + 1))
    return counts


def _events_between(business, branch, first, last):
    """The bookings with their event on one of these days (HOME-3)."""
    return (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(first_day__lte=last, last_day__gte=first)
        .exclude(status__in=NOT_AN_EVENT)
    )


def month_away(day, step):
    """The first day of the month this many months after the one of this day, or before it."""
    months = day.year * 12 + day.month - 1 + step
    return date(months // 12, months % 12 + 1, 1)


@dataclass(frozen=True)
class LoadOnADay:
    """A load on a day that it goes out, comes back, or both."""

    booking: Booking
    goes_out: bool
    comes_back: bool


def loads_by_day(business, branch, first, last):
    """The loads that go out or come back on each day from `first` to `last`, by the clock (HOME-3).
    One that has left stands on the day it did, whatever was planned, and one that is counted on the
    day it came back. The others stand on the day they are due."""
    begin, end = start_of(first), start_of(last + A_DAY)
    left_at = when_it_became(business, branch, Status.OUT)
    counted_at = when_it_became(business, branch, Status.BACK)
    bookings = (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .exclude(status__in=NOT_AN_EVENT)
        .annotate(
            goes_at=Case(When(status=Status.BOOKED, then=F("loading_at")), default=left_at),
            comes_at=Case(When(status__in=HOLDING, then=F("back_at")), default=counted_at),
        )
        .filter(Q(goes_at__gte=begin, goes_at__lt=end) | Q(comes_at__gte=begin, comes_at__lt=end))
        .select_related("customer", "venue")
    )
    moves = []
    for booking in bookings:
        goes, comes = _day_of(booking.goes_at), _day_of(booking.comes_at)
        if goes:
            load = LoadOnADay(booking, goes_out=True, comes_back=comes == goes)
            moves.append((booking.goes_at, booking.number, goes, load))
        if comes and comes != goes:
            load = LoadOnADay(booking, goes_out=False, comes_back=True)
            moves.append((booking.comes_at, booking.number, comes, load))
    by_day = defaultdict(list)
    for _at, _number, day, load in sorted(moves, key=lambda move: move[:2]):
        if first <= day <= last:
            by_day[day].append(load)
    return by_day


def _day_of(moment):
    return timezone.localdate(moment) if moment else None


# ---------------------------------------------------------------------------
# A day of the calendar


@dataclass(frozen=True)
class DayRow:
    """One event of a day, or one load of it."""

    booking: Booking
    status: ShownStatus
    goes_out: bool = False
    comes_back: bool = False


@dataclass(frozen=True)
class DayBox:
    """What is on one day of the calendar, for one role (HOME-6)."""

    date: date
    rows: list
    is_past: bool
    #: Whether a load of it is not back yet, since a day before today.
    has_late_load: bool


def day_box(business, branch, day, *, now, of_loads, with_late_loads, with_money):
    """The events of a day, or its loads for a role that works with those. `with_late_loads` adds to
    the events each load that was due back then and is not here yet."""
    if of_loads:
        loads = loads_by_day(business, branch, day, day)[day]
        rows = [
            DayRow(load.booking, _status_of_load(load.booking, now), load.goes_out, load.comes_back)
            for load in loads
        ]
    else:
        found = _events_between(business, branch, day, day)
        if with_late_loads:
            found = found | _not_back_since(business, branch, day)
        events = found.select_related("customer", "venue").order_by("first_day", "loading_at")
        rows = [
            DayRow(one, shown_status(one, now, with_money=with_money))
            for one in events
            if one.first_day <= day <= one.last_day or one.days_late(now)
        ]
    return DayBox(
        date=day,
        rows=rows,
        is_past=day < timezone.localdate(now),
        has_late_load=any(_is_not_back(row.booking, now) for row in rows),
    )


def _not_back_since(business, branch, day):
    """The loads that are out and were due back on this day."""
    bookings = Booking.objects.for_business(business).for_branch(branch)
    due_then = {"back_at__gte": start_of(day), "back_at__lt": start_of(day + A_DAY)}
    return bookings.filter(status=Status.OUT, **due_then)


def _is_not_back(booking, now):
    return booking.status == Status.OUT and booking.days_late(now) > 0


def _status_of_load(booking, now):
    """What is still to do with a load, or that it is done. No word about money (ROLE-18)."""
    if not booking.days_late(now):
        if booking.status == Status.BOOKED:
            return ShownStatus(_("To load"), "warning")
        if booking.status in (Status.BACK, Status.BILLED):
            return ShownStatus(str(Status.BACK.label), "success")
    return shown_status(booking, now, with_money=False)


# ---------------------------------------------------------------------------
# The coming events


@dataclass(frozen=True)
class Hands:
    """The loads of one hand-over line on a card, added up."""

    loads: list

    @property
    def pieces(self):
        return sum(load.pieces for load in self.loads)

    @property
    def who(self):
        """The customer, or how many events when there are more."""
        names = {load.hold.booking: load.hold.customer for load in self.loads}
        if len(names) == 1:
            return next(iter(names.values()))
        return ngettext("%(n)s event", "%(n)s events", len(names)) % {"n": len(names)}

    @property
    def days_late(self):
        return max(load.hold.days_late for load in self.loads)

    @property
    def loading_at(self):
        """The first loading time of them. None when all wait for a second trip, which has no time
        of its own (GODOWN-11): the hold of one starts when the first load left."""
        times = (load.hold.starts for load in self.loads if not load.hold.booking_is_out)
        return min(times, default=None)


@dataclass(frozen=True)
class EventCard:
    """One event that is booked or out, with how its pieces stand."""

    booking: Booking
    look: BookingLook
    today: date

    @property
    def is_far(self):
        """Whether the event is so far away that a weekday alone would not say which one."""
        return (self.booking.first_day - self.today).days >= FAR

    @property
    def trip(self):
        """Where the trip of its pieces is: done, now, next, or nothing yet, for the loading, the
        event and the way back."""
        if self.booking.status == Status.BOOKED:
            return {"loading": "next", "event": "", "back": ""}
        if self.today > self.booking.last_day:
            return {"loading": "done", "event": "done", "back": "next"}
        has_begun = self.booking.first_day <= self.today
        return {"loading": "done", "event": "now" if has_begun else "next", "back": ""}

    @property
    def pieces(self):
        """The pieces of the stock. What is borrowed is said apart, in the box."""
        return sum(one.line.pieces for one in self.look.lines)

    # A card has at most one line in and one line out (docs/DESIGN.md). Of the lines in, the first
    # one there is: short even when everything comes back, a late load, a plain hand-over.

    @property
    def waits_for_late(self):
        return Hands(self.look.late_loads) if self.look.late_loads else None

    @property
    def comes_from(self):
        return Hands(self.look.comes_from) if self.look.comes_from else None

    @property
    def goes_to(self):
        return Hands(self.look.goes_to) if self.look.goes_to else None


@dataclass(frozen=True)
class EventDay:
    date: date
    cards: list


@dataclass(frozen=True)
class ComingEvents:
    """The events from today on, as far as they were asked for (HOME-2)."""

    days: list
    #: The last day of the parts that are shown, and whether that is the first part alone.
    until: date
    is_first_part: bool
    #: How many more there are, and the last day of the part with the next one.
    later: int
    next_until: date | None
    next_day: date | None


def coming_events(business, branch, *, now, until=None):
    """Every event that is Booked or Out and not over, by its first day; one that has begun stands
    under today (HOME-1). They come in parts of two weeks, as far as the day `until`. A part with
    nothing in it is passed over, so a tap on the button always shows something (HOME-2)."""
    today = timezone.localdate(now)
    events = [
        (max(one.first_day, today), one)
        for one in Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(status__in=HOLDING, last_day__gte=today)
        .select_related("customer", "venue")
        .order_by("loading_at", "number")
    ]
    events.sort(key=lambda event: event[0])

    first_part = today + PART
    if events:
        first_part = _part_with(events[0][0], first_part)
    until = max(until or first_part, first_part)
    shown = [event for event in events if event[0] <= until]
    later = events[len(shown) :]
    looks = look_at_bookings(business, branch, [one for _day, one in shown], now)
    return ComingEvents(
        days=[
            EventDay(day, [EventCard(one, looks[one.pk], today) for _day, one in on_it])
            for day, on_it in groupby(shown, key=lambda event: event[0])
        ],
        until=until,
        is_first_part=until == first_part,
        later=len(later),
        next_until=_part_with(later[0][0], until) if later else None,
        next_day=later[0][0] if later else None,
    )


def _part_with(day, end):
    """The last day of the part that holds this day, counted on from a part that ends on `end`."""
    return end if day <= end else end + PART * -(-(day - end) // PART)


def event_card(business, branch, booking, *, now):
    look = look_at_bookings(business, branch, [booking], now)[booking.pk]
    return EventCard(booking, look, timezone.localdate(now))
