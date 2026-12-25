"""Reading across every part, for the pages of home (docs/ARCHITECTURE.md). The rules:
docs/rules/bookings.md, Home."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import groupby

from django.db.models import Case, F, Q, When
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.bookings.balance import balances_of
from apps.bookings.models import HOLDING, Booking, Status
from apps.bookings.selectors import (
    BookingLook,
    ShownStatus,
    look_at_bookings,
    shown_status,
    shown_statuses,
    sums_of,
    when_it_became,
)
from apps.core.days import month_away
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
    #: The loads that were due on it and are still open: out and not back yet, and booked and not
    #: marked Out. Only on a past day, and only for a role that is told (HOME-4).
    not_back: int = 0
    not_marked_out: int = 0
    #: Whether an event of this day still waits for its final bill, and whether one has a balance.
    #: Only on a past day, and only for a role that sees money (HOME-4).
    has_bill_to_make: bool = False
    has_balance_due: bool = False

    @property
    def heat(self):
        """How dark its gold is, from 0. A past day is plain (HOME-4, HOME-7)."""
        return 0 if self.is_past else min(self.count, BUSIEST)

    @property
    def sign(self):
        """The icon of what is still open on a past day, or nothing: then the day is plain. A load
        comes before money."""
        if self.not_back or self.not_marked_out:
            return "truck"
        return "indian-rupee" if self.has_bill_to_make or self.has_balance_due else ""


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


def month_calendar(
    business,
    branch,
    month,
    *,
    now,
    first,
    last,
    of_loads=False,
    with_late_loads=False,
    with_money=False,
):
    """The month of this day with its events, or the nearest one from the month of the day `first`
    to the month of the day `last`. With `of_loads` its days count the loads that go out or come
    back, from today on. `with_late_loads` puts on a past day the loads that were due on it and are
    still open (HOME-4); with `of_loads` too, those are what it counts. `with_money` marks a past
    day whose events still have a bill to make or a balance, for a role that sees money."""
    today = timezone.localdate(now)
    first, last = first.replace(day=1), last.replace(day=1)
    month = min(max(month.replace(day=1), first), last)
    before, after = month_away(month, -1), month_away(month, 1)

    monday = month - timedelta(days=month.weekday())
    weeks = -(-(after - monday).days // 7)
    days = [monday + timedelta(days=n) for n in range(weeks * 7)]
    if of_loads:
        loads = loads_by_day(business, branch, max(days[0], today), days[-1], now=now)
        counts = Counter({day: len(on_it) for day, on_it in loads.items()})
    else:
        counts = events_by_day(business, branch, days[0], days[-1])
    not_back, not_marked_out = Counter(), Counter()
    if with_late_loads and days[0] < today:
        late = late_loads(business, branch, days[0], min(days[-1], today - A_DAY))
        for status, loading_at, back_at in late.values_list("status", "loading_at", "back_at"):
            if status == Status.OUT:
                not_back[_day_of(back_at)] += 1
            else:
                not_marked_out[_day_of(loading_at)] += 1
        if of_loads:
            counts += not_back + not_marked_out
    to_bill, due = set(), set()
    if with_money and days[0] < today:
        last_past = min(days[-1], today - A_DAY)
        to_bill, due = days_with_open_money(business, branch, days[0], last_past)
    return MonthCalendar(
        month=month,
        days=[
            CalendarDay(
                day,
                is_outside=day.replace(day=1) != month,
                is_past=day < today,
                is_today=day == today,
                count=counts[day],
                not_back=not_back[day],
                not_marked_out=not_marked_out[day],
                has_bill_to_make=day in to_bill,
                has_balance_due=day in due,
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


def late_loads(business, branch, first, last):
    """The loads that were due on one of these days, all before today, and are still open: out and
    not back yet, or booked and not marked Out (GODOWN-2). Each is due once, as it says itself in
    Booking.days_late()."""
    begin, end = start_of(first), start_of(last + A_DAY)
    return (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(
            Q(status=Status.OUT, back_at__gte=begin, back_at__lt=end)
            | Q(status=Status.BOOKED, loading_at__gte=begin, loading_at__lt=end)
        )
    )


def days_with_open_money(business, branch, first, last):
    """The days from `first` to `last` with an event that waits for its final bill, and those with
    one that has a balance (HOME-4). An event of several days counts on its first one."""
    found = list(
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(first_day__gte=first, first_day__lte=last, status__in=(Status.BACK, Status.BILLED))
        .only("status", "first_day")
    )
    balances = balances_of(business, branch, found)
    return (
        {one.first_day for one in found if one.status == Status.BACK},
        {one.first_day for one in found if balances.get(one.pk, 0) > 0},
    )


@dataclass(frozen=True)
class LoadOnADay:
    """A load on a day that it goes out, comes back, or both."""

    booking: Booking
    goes_out: bool
    comes_back: bool


def loads_by_day(business, branch, first, last, *, now):
    """The loads that go out or come back on each day from `first` to `last`, by the clock (HOME-3).
    One that has left stands on the day it did, whatever was planned, and one that is counted on the
    day it came back. The others stand on the day they are due. One that never left cannot have come
    back, so on a past day it stands only where it was due to leave."""
    today = timezone.localdate(now)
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
        if booking.status == Status.BOOKED and comes < today:
            comes = None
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
    the events each load that was due then and is still open."""
    if of_loads:
        loads = loads_by_day(business, branch, day, day, now=now)[day]
        rows = [
            DayRow(load.booking, _status_of_load(load.booking, now), load.goes_out, load.comes_back)
            for load in loads
        ]
    else:
        found = _events_between(business, branch, day, day)
        if with_late_loads and day < timezone.localdate(now):
            found = found | late_loads(business, branch, day, day)
        events = found.select_related("customer", "venue").order_by("first_day", "loading_at")
        statuses = shown_statuses(business, branch, events, now, with_money=with_money)
        rows = [DayRow(one, statuses[one.pk]) for one in events]
    return DayBox(
        date=day,
        rows=rows,
        is_past=day < timezone.localdate(now),
        has_late_load=any(_is_not_back(row.booking, now) for row in rows),
    )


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


def late_hands(look):
    """The late loads that a booking waits for, as one line, or None (AVAIL-19)."""
    return Hands(look.late_loads) if look.late_loads else None


@dataclass(frozen=True)
class EventCard:
    """One event that is booked or out, with how its pieces stand."""

    booking: Booking
    look: BookingLook
    #: Every piece that goes, borrowed ones too, as on the booking's page and the Loading Sheet.
    pieces: int
    now: datetime

    @property
    def today(self):
        return timezone.localdate(self.now)

    @property
    def is_not_marked_out(self):
        """Whether its load was due to leave on an earlier day, and nobody marked it Out
        (GODOWN-2, HOME-8)."""
        return self.booking.status == Status.BOOKED and self.booking.days_late(self.now) > 0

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

    # A card has at most one line in and one line out (docs/DESIGN.md). Of the lines in, the first
    # one there is: short even when everything comes back, a late load, a plain hand-over.

    @property
    def waits_for_late(self):
        return late_hands(self.look)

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
    cards = _cards(business, branch, [one for _day, one in shown], now)
    return ComingEvents(
        days=[
            EventDay(day, [cards[one.pk] for _day, one in on_it])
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
    return _cards(business, branch, [booking], now)[booking.pk]


def _cards(business, branch, bookings, now):
    looks = look_at_bookings(business, branch, bookings, now)
    sums = sums_of(business, branch, bookings)
    return {one.pk: EventCard(one, looks[one.pk], sums[one.pk].pieces, now) for one in bookings}
