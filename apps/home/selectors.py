"""Reading across every part, for the pages of home (docs/ARCHITECTURE.md). The rules:
docs/rules/bookings.md, Home."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone

from apps.bookings.models import Booking, Status

#: From this many events on, a day has the darkest gold.
BUSIEST = 5

#: A day of the calendar counts no event of these (HOME-3).
NOT_AN_EVENT = (Status.ESTIMATE, Status.CANCELLED)


@dataclass(frozen=True)
class CalendarDay:
    date: date
    #: A day of the month before or after. It only fills its week.
    is_outside: bool
    is_past: bool
    is_today: bool
    #: How many events are on it.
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


def month_calendar(business, branch, month, *, now, first, last):
    """The month of this day with its events, or the nearest one from the month of the day `first`
    to the month of the day `last`."""
    today = timezone.localdate(now)
    first, last = first.replace(day=1), last.replace(day=1)
    month = min(max(month.replace(day=1), first), last)
    before, after = _month_beside(month, -1), _month_beside(month, 1)

    monday = month - timedelta(days=month.weekday())
    weeks = -(-(after - monday).days // 7)
    days = [monday + timedelta(days=n) for n in range(weeks * 7)]
    events = events_by_day(business, branch, days[0], days[-1])
    return MonthCalendar(
        month=month,
        days=[
            CalendarDay(
                day,
                is_outside=day.replace(day=1) != month,
                is_past=day < today,
                is_today=day == today,
                count=events[day],
            )
            for day in days
        ],
        before=before if before >= first else None,
        after=after if after <= last else None,
        is_now=month == today.replace(day=1),
    )


def events_by_day(business, branch, first, last):
    """How many events are on each day from `first` to `last`. One over several days counts on each
    of them (HOME-3)."""
    events = (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(first_day__lte=last, last_day__gte=first)
        .exclude(status__in=NOT_AN_EVENT)
        .values_list("first_day", "last_day")
    )
    counts = Counter()
    for first_day, last_day in events:
        begins, ends = max(first_day, first), min(last_day, last)
        counts.update(begins + timedelta(days=n) for n in range((ends - begins).days + 1))
    return counts


def _month_beside(month, step):
    """The first day of the month after this one, or before it."""
    return (month + timedelta(days=31 if step > 0 else -1)).replace(day=1)
