"""What the Owner's page shows (docs/rules/overview.md): what needs them, the month in money, the
items that earn most, and the last months. Every figure is worked out from its records, by the same
functions as on the other pages (OVER-7)."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import NamedTuple

from django.db.models import F, Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.bills.selectors import (
    balances_due,
    money_to_give_back,
    open_balances,
    received_between,
)
from apps.bookings.models import HOLDING, Booking, Status
from apps.bookings.selectors import (
    BookingLook,
    items_that_earn,
    look_at_bookings,
    sums_of,
    when_it_became,
)
from apps.core.days import month_away
from apps.home.selectors import A_DAY, NOT_AN_EVENT, late_hands
from apps.stock.selectors import items_with_no_price
from apps.users.selectors import details_of

#: This many of each kind stand open. The rest wait behind one tap.
SHOWN = 4

#: A balance is said here when the event was more than this many days ago (OVER-2).
DAYS_TO_PAY = 14

#: How many months the arrows go, to each side: back to the same month of last year (OVER-3).
ARROWS_GO = 12

#: How many items are named, and how many months stand side by side (OVER-4, OVER-5).
MOST_ITEMS = 6
LAST_MONTHS = 6


# ---------------------------------------------------------------------------
# What needs the Owner


class What(StrEnum):
    """What can need the Owner, the worst first (OVER-2)."""

    LATE = "late"
    SHORT = "short"
    GIVE_BACK = "give_back"
    BILL = "bill"
    BALANCE = "balance"
    NO_PRICE = "no_price"
    DETAILS = "details"


@dataclass(frozen=True)
class Need:
    """One kind of work that waits, with a row for each. What a row is depends on its kind."""

    what: What
    rows: list

    @property
    def first(self):
        return self.rows[:SHOWN]

    @property
    def rest(self):
        return self.rows[SHOWN:]


class LateLoad(NamedTuple):
    booking: Booking
    days: int


class ShortBooking(NamedTuple):
    booking: Booking
    look: BookingLook

    @property
    def waits_for_late(self):
        return late_hands(self.look)


class OldBalance(NamedTuple):
    booking: Booking
    amount: Decimal
    #: Since the last day of the event.
    days: int


def what_needs_you(business, branch, *, now, balances):
    """Each kind that has something, the worst first. `balances` is what open_balances() gave, so
    the money is read once for the whole page."""
    today = timezone.localdate(now)
    at_work = (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(status__in=(*HOLDING, Status.BACK))
        .select_related("customer")
        .annotate(counted_at=Coalesce(when_it_became(business, branch, Status.BACK), F("back_at")))
        .order_by("loading_at", "number")
    )
    holding = [booking for booking in at_work if booking.status in HOLDING]
    counted = [booking for booking in at_work if booking.status == Status.BACK]
    looks = look_at_bookings(business, branch, holding, now)

    late = [LateLoad(booking, booking.days_late(now)) for booking in holding]
    old = [
        OldBalance(due.booking, due.balance, (today - due.booking.last_day).days)
        for due in balances_due(business, branch, balances)
    ]
    details = details_of(business)
    needs = [
        Need(What.LATE, sorted((one for one in late if one.days), key=lambda one: -one.days)),
        # What its own page and its card on Home show in red (AVAIL-17).
        Need(
            What.SHORT,
            [
                ShortBooking(booking, looks[booking.pk])
                for booking in holding
                if looks[booking.pk].pieces_short_in_red
            ],
        ),
        Need(What.GIVE_BACK, money_to_give_back(business, branch, now, balances)),
        Need(What.BILL, sorted(counted, key=lambda booking: booking.counted_at)),
        Need(What.BALANCE, [one for one in old if one.days > DAYS_TO_PAY]),
        Need(What.NO_PRICE, items_with_no_price(business)),
        # Until its first save, a paper shows the name alone (PAPER-17).
        Need(What.DETAILS, [details] if details._state.adding else []),
    ]
    return [need for need in needs if need.rows]


# ---------------------------------------------------------------------------
# The months


@dataclass(frozen=True)
class MonthRent:
    """The rent booked for the events of one month, beside that of the other months."""

    first: date
    rent: Decimal
    #: How long its bar is, from 0 to 100, which is the best of these months.
    width: int


@dataclass(frozen=True)
class MonthInMoney:
    """One month (OVER-3), with the items that earn most in it (OVER-4)."""

    #: Its first day, and the first day of the months beside it. None where the arrows end.
    first: date
    before: date | None
    after: date | None
    is_now: bool
    rent: Decimal
    received: Decimal
    items: list


@dataclass(frozen=True)
class Overview:
    needs: list
    month: MonthInMoney
    #: Every balance as it is today, whatever month is shown.
    to_collect: Decimal
    #: The last months, this one first (OVER-5).
    months: list


def overview_of(business, branch, *, now, month=None):
    """The whole page. `month` is the first day of a month; one that the arrows do not reach shows
    the nearest one, and none shows this month."""
    this_month = timezone.localdate(now).replace(day=1)
    oldest, newest = (month_away(this_month, step) for step in (-ARROWS_GO, ARROWS_GO))
    first = min(max(month or this_month, oldest), newest)
    before, after = month_away(first, -1), month_away(first, 1)

    last_months = [month_away(this_month, -step) for step in range(LAST_MONTHS)]
    events = events_by_month(business, branch, [*last_months, first])
    sums = sums_of(business, branch, [booking for of_it in events.values() for booking in of_it])
    rents = {
        one: sum((sums[booking.pk].rent for booking in of_it), Decimal(0))
        for one, of_it in events.items()
    }
    balances = open_balances(business, branch)
    return Overview(
        needs=what_needs_you(business, branch, now=now, balances=balances),
        month=MonthInMoney(
            first=first,
            before=before if before >= oldest else None,
            after=after if after <= newest else None,
            is_now=first == this_month,
            rent=rents[first],
            received=received_between(business, branch, first, after - A_DAY),
            items=items_that_earn(business, branch, events[first], most=MOST_ITEMS),
        ),
        to_collect=sum(
            (one.balance for one in balances_due(business, branch, balances)), Decimal(0)
        ),
        months=_side_by_side({one: rents[one] for one in last_months}),
    )


def events_by_month(business, branch, months):
    """The bookings whose event is in each of these months and that are booked or later (OVER-3,
    OVER-6), by the first day of the month. As on the list of bookings, an event belongs to the
    month of its first day, so one over a month's last night counts once."""
    in_one_of_them = Q()
    for month in months:
        in_one_of_them |= Q(first_day__gte=month, first_day__lt=month_away(month, 1))
    bookings = (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(in_one_of_them)
        .exclude(status__in=NOT_AN_EVENT)
        .only("first_day")
    )
    by_month = defaultdict(list, {month: [] for month in months})
    for booking in bookings:
        by_month[booking.first_day.replace(day=1)].append(booking)
    return by_month


def _side_by_side(rents):
    best = max(rents.values())
    return [
        # The smallest rent still has a bar that can be seen.
        MonthRent(month, rent, width=max(round(rent * 100 / best), 1) if rent else 0)
        for month, rent in rents.items()
    ]
