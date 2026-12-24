"""The month calendar of Home and Availability (docs/rules/bookings.md, Home)."""

from datetime import date, timedelta

import pytest

from apps.bookings.models import Status
from apps.bookings.tests.conftest import NOW, on
from apps.bookings.tests.factories import BookingFactory
from apps.businesses.tests.factories import BranchFactory
from apps.home.selectors import events_by_day, month_calendar

pytestmark = pytest.mark.django_db

TODAY, LAST = on(12), on(12) + timedelta(days=730)


@pytest.fixture
def tray(office):
    return office.item(1000)


@pytest.fixture
def month_of(office):
    def shown(day, first=TODAY, last=LAST):
        return month_calendar(*office.place, day, now=NOW, first=first, last=last)

    return shown


def counts_of(office):
    """The days of December with an event on them, and how many."""
    counts = events_by_day(*office.place, on(1), on(31))
    return {day.day: count for day, count in counts.items() if count}


def test_home_3_a_day_counts_each_event_that_is_on_it(office, tray):
    office.booked({tray: 1}, day=20)
    office.booked({tray: 1}, day=20)
    office.booked({tray: 1}, day=21)

    assert counts_of(office) == {20: 2, 21: 1}


def test_home_3_an_event_over_several_days_counts_on_each_of_them(office, tray):
    office.booked({tray: 1}, first_day=on(20), last_day=on(23))
    office.booked({tray: 1}, day=22)

    assert counts_of(office) == {20: 1, 21: 1, 22: 2, 23: 1}


def test_home_3_an_event_that_goes_past_the_month_counts_only_inside_it(office, tray):
    office.booked({tray: 1}, first_day=on(30), last_day=on(34))

    assert counts_of(office) == {30: 1, 31: 1}
    assert events_by_day(*office.place, on(32), on(62)) == {on(32): 1, on(33): 1, on(34): 1}


@pytest.mark.parametrize("status", Status)
def test_home_3_an_estimate_and_a_cancelled_one_never_count(office, status):
    BookingFactory(branch=office.branch, status=status, first_day=on(20), last_day=on(20))

    not_counted = status in ("estimate", "cancelled")
    assert counts_of(office) == ({} if not_counted else {20: 1})


def test_home_3_an_event_of_another_branch_or_business_never_counts(office):
    for branch in (BranchFactory(business=office.business), BranchFactory()):
        BookingFactory(branch=branch, status=Status.BOOKED, first_day=on(20), last_day=on(20))

    assert counts_of(office) == {}


@pytest.mark.parametrize(
    ("month", "first", "last"),
    [
        # From a Tuesday to a Thursday.
        (date(2026, 12, 1), date(2026, 11, 30), date(2027, 1, 3)),
        # February 2027 is four whole weeks, from a Monday to a Sunday.
        (date(2027, 2, 1), date(2027, 2, 1), date(2027, 2, 28)),
        # August 2027 needs six weeks.
        (date(2027, 8, 1), date(2027, 7, 26), date(2027, 9, 5)),
    ],
)
def test_home_7_a_month_is_whole_weeks_from_a_monday(month_of, month, first, last):
    calendar = month_of(month + timedelta(days=5))

    assert calendar.month == month
    assert (calendar.days[0].date, calendar.days[-1].date) == (first, last)
    assert [day.date for day in calendar.days] == [
        first + timedelta(days=n) for n in range((last - first).days + 1)
    ]
    assert [day.date for day in calendar.days if not day.is_outside] == [
        day.date for day in calendar.days if day.date.month == month.month
    ]


def test_home_7_a_busier_day_is_darker_up_to_five_and_a_past_day_is_plain(office, month_of):
    for day, events in ((11, 2), (12, 1), (20, 4), (21, 7)):
        for _ in range(events):
            BookingFactory(
                branch=office.branch, status=Status.BOOKED, first_day=on(day), last_day=on(day)
            )

    days = {day.date.day: day for day in month_of(TODAY).days if not day.is_outside}

    assert {n: days[n].count for n in (11, 12, 13, 20, 21)} == {11: 2, 12: 1, 13: 0, 20: 4, 21: 7}
    assert {n: days[n].heat for n in (11, 12, 13, 20, 21)} == {11: 0, 12: 1, 13: 0, 20: 4, 21: 5}
    assert [n for n, day in days.items() if day.is_past] == list(range(1, 12))
    assert [n for n, day in days.items() if day.is_today] == [12]


def test_home_7_the_calendar_goes_from_its_first_month_to_its_last(month_of):
    december = month_of(TODAY)
    assert (december.before, december.after) == (None, date(2027, 1, 1))
    assert december.is_now

    january = month_of(date(2027, 1, 31))
    assert (january.before, january.after) == (date(2026, 12, 1), date(2027, 2, 1))
    assert not january.is_now

    # Two years after 12 December 2026 is 11 December 2028.
    last = month_of(date(2028, 12, 1))
    assert (last.before, last.after) == (date(2028, 11, 1), None)


@pytest.mark.parametrize(
    ("asked", "shown"),
    [
        (date.min, date(2026, 12, 1)),
        (date(2026, 11, 30), date(2026, 12, 1)),
        (date(2029, 1, 1), date(2028, 12, 1)),
        (date.max, date(2028, 12, 1)),
    ],
)
def test_home_7_a_month_past_an_end_shows_the_nearest_one(month_of, asked, shown):
    assert month_of(asked).month == shown


def test_a_busy_month_costs_one_query(office, month_of, django_assert_num_queries):
    for day in range(12, 31):
        BookingFactory(branch=office.branch, status=Status.BOOKED, first_day=on(day))

    with django_assert_num_queries(1):
        month_of(TODAY)
