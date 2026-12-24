"""Reads what the page Accounts, the page All payments and the month's file show (BILL-24,
BILL-25)."""

import csv
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from itertools import groupby

from django.db.models import Min
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.bills.models import HAS_A_WAY, Kind, Payment, Way
from apps.bills.selectors import balances_due, money_to_give_back, open_balances
from apps.bookings.models import Booking, Status
from apps.bookings.selectors import sums_of, when_it_became
from apps.core.days import month_away
from apps.stock.availability import start_of

#: The payments of this many days stand on Accounts, today among them.
DAYS_SHOWN = 7


# ---------------------------------------------------------------------------
# Payments, day by day


@dataclass(frozen=True)
class PaymentDay:
    date: date
    rows: list


@dataclass(frozen=True)
class WaySum:
    """What came in one way, or went back."""

    way: str
    amount: Decimal


@dataclass(frozen=True)
class PaymentList:
    """The money that changed hands over some days: received, and given back. What was kept or moved
    is not here, because no money came or went (BILL-23)."""

    days: list
    #: How much came each way, and how much went back each way, in the order of the ways (BILL-25).
    received: list
    given_back: list


def _money_that_moved(business, branch):
    payments = Payment.objects.for_business(business).for_branch(branch).counted()
    return payments.filter(kind__in=HAS_A_WAY).select_related("booking__customer")


def _listed(payments, day_of):
    """These payments, which come in the order of their days."""
    sums = defaultdict(Decimal)
    for one in payments:
        sums[one.kind, one.way] += one.amount
    return PaymentList(
        days=[PaymentDay(day, list(of_it)) for day, of_it in groupby(payments, key=day_of)],
        received=_by_way(sums, Kind.RECEIVED),
        given_back=_by_way(sums, Kind.GIVEN_BACK),
    )


def _by_way(sums, kind):
    return [WaySum(str(way.label), sums[kind, way]) for way in Way if (kind, way) in sums]


# ---------------------------------------------------------------------------
# Accounts


@dataclass(frozen=True)
class BillToMake:
    """A booking that is Back, so its final bill is next (BILL-7)."""

    booking: Booking
    back_on: datetime | None
    rent: Decimal


@dataclass(frozen=True)
class Accounts:
    """The money work that waits, in the order to do it (BILL-24)."""

    to_give_back: list
    to_make: list
    due: list
    #: By the day they were typed, the newest first.
    payments: PaymentList

    @property
    def to_collect(self):
        """Every balance that is due, added up."""
        return sum((one.balance for one in self.due), Decimal(0))


def accounts_page(business, branch, *, now):
    balances = open_balances(business, branch)
    return Accounts(
        to_give_back=money_to_give_back(business, branch, now, balances),
        to_make=bills_to_make(business, branch),
        due=balances_due(business, branch, balances),
        payments=payments_typed_lately(business, branch, now=now),
    )


def bills_to_make(business, branch):
    """The bookings that are Back, the oldest event first."""
    bookings = list(
        Booking.objects.for_business(business)
        .for_branch(branch)
        .filter(status=Status.BACK)
        .select_related("customer")
        .annotate(became_back=when_it_became(business, branch, Status.BACK))
        .order_by("first_day", "number")
    )
    sums = sums_of(business, branch, bookings)
    return [BillToMake(one, one.became_back, sums[one.pk].rent) for one in bookings]


def payments_typed_lately(business, branch, *, now):
    """The payments of the last 7 days by the day they were typed, so one that is typed late is not
    missed (BILL-24)."""
    first = timezone.localdate(now) - timedelta(days=DAYS_SHOWN - 1)
    typed = _money_that_moved(business, branch).filter(made_at__gte=start_of(first))
    return _listed(typed.order_by("-made_at", "-pk"), lambda one: timezone.localdate(one.made_at))


# ---------------------------------------------------------------------------
# All payments


def payments_of_month(business, branch, month):
    """The payments of the month that begins on this day, by the day they were paid, the newest
    first (BILL-25)."""
    return _listed(_paid_in(business, branch, month, "-paid_on", "-made_at", "-pk"), _paid_on)


def _paid_in(business, branch, month, *order):
    paid = _money_that_moved(business, branch)
    return paid.filter(paid_on__gte=month, paid_on__lt=month_away(month, 1)).order_by(*order)


def _paid_on(payment):
    return payment.paid_on


def first_month(business, branch):
    """The first day of the first month with a payment, or None."""
    first = _money_that_moved(business, branch).aggregate(first=Min("paid_on"))["first"]
    return first and first.replace(day=1)


#: What a spreadsheet reads as the start of a formula. It may look past a space, and past the
#: quotation marks of a cell that it splits at another sign than the comma.
STARTS_A_FORMULA = re.compile(r'["\s]*[=+@-]')
#: What it reads as a number, a date or a time: digits with only such signs between them, and the E
#: of a number like 12E5.
READS_AS_A_NUMBER = re.compile(r"[\d .,:/()%$₹-]+(E[\d+-]+)?", re.IGNORECASE)


def _typed(text):
    """What a person typed, as a cell that stays as they typed it. A spreadsheet would show the
    cheque 000123 as 123, and lose the last digits of a long reference. It leaves what begins with a
    ' alone."""
    plain = unicodedata.normalize("NFKC", text)
    if READS_AS_A_NUMBER.fullmatch(plain):
        return f"'{text}"
    # One that splits a line at ";" or a tab begins a cell of its own behind each of them, in quotes
    # or not.
    return "".join(map(_no_formula, re.split(r"([;\t])", text)))


def _no_formula(text):
    """Never the start of a formula: not in a name like "=1+1", nor behind a space or a quotation
    mark, nor with the wide signs of another keyboard."""
    plain = unicodedata.normalize("NFKC", text)
    return f"'{text}" if STARTS_A_FORMULA.match(plain) else text


def month_as_csv(business, branch, month):
    """The payments of a month for a spreadsheet, the first day first (BILL-25). What was received
    and what was given back stand in two columns, so each adds up on its own."""
    rows = [
        [
            _("Date"),
            _("Booking"),
            _("Customer"),
            _("Event"),
            _("How"),
            _("Reference"),
            _("Received"),
            _("Given back"),
        ]
    ]
    for one in _paid_in(business, branch, month, "paid_on", "made_at", "pk"):
        amount, is_received = floatformat(one.amount, "2u"), one.kind == Kind.RECEIVED
        rows.append(
            [
                one.paid_on.isoformat(),
                str(one.booking.number),
                _typed(one.booking.customer.name),
                _typed(one.booking.event),
                one.get_way_display(),
                _typed(one.reference),
                amount if is_received else "",
                "" if is_received else amount,
            ]
        )
    written = StringIO()
    csv.writer(written, quoting=csv.QUOTE_ALL).writerows(rows)
    # The mark at the start tells Excel that it is UTF-8, so a name in Malayalam stays one.
    return written.getvalue().encode("utf-8-sig")
