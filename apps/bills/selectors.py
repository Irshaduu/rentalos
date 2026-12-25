"""Reads the money of the bookings: the extra charges, the final bill, what was paid, and what is
still to pay (BILL-2).

Everything is worked out from the rows each time, and nothing is stored (ADR-0024). What a final
bill adds up to is worked out in one place, Sums, before it is made and after.
"""

import hashlib
import json
import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby

from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.template.defaultfilters import floatformat
from django.utils.translation import gettext as _

from apps.bills.models import (
    ROUND_TO,
    TAKES,
    TAKES_CHARGES,
    Charge,
    ExtraCharge,
    FinalBill,
    FinalBillLine,
    Kind,
    LineKind,
    Payment,
    RoundTo,
)
from apps.bookings.models import Booking, Status
from apps.bookings.selectors import (
    RentAndCost,
    borrowed_of,
    lines_of,
    never_booked,
    rent_and_cost,
)
from apps.core.money import HIGHEST_AMOUNT, in_rupees
from apps.core.text import named_file
from apps.godown.selectors import Gone, gone_of
from apps.stock.selectors import more_than_owned
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of

# ---------------------------------------------------------------------------
# What a final bill adds up to

RENTED = (LineKind.RENT, LineKind.BORROWED)
GONE = (LineKind.MISSING, LineKind.BROKEN)


@dataclass(frozen=True)
class Sums:
    """What a final bill adds up to (BILL-3): the page, the save and the paper all ask here. Its
    lines are saved ones of a bill that was made, or what they would be."""

    lines: list
    discount: Decimal = Decimal(0)
    round_off: Decimal = Decimal(0)

    @property
    def rent(self):
        """With the rent of what was borrowed."""
        return self._of(*RENTED)

    @property
    def charges(self):
        return self._of(LineKind.CHARGE)

    @property
    def gone(self):
        return self._of(*GONE)

    @property
    def rent_lines(self):
        return [line for line in self.lines if line.kind in RENTED]

    @property
    def pieces(self):
        """How many pieces the rent is for."""
        return sum(line.pieces for line in self.rent_lines)

    @property
    def charge_lines(self):
        return [line for line in self.lines if line.kind == LineKind.CHARGE]

    @property
    def gone_lines(self):
        return [line for line in self.lines if line.kind in GONE]

    @property
    def before_discount(self):
        return self._of(*LineKind)

    @property
    def before_round_off(self):
        return self.before_discount - self.discount

    @property
    def total(self):
        return self.before_round_off + self.round_off

    def _of(self, *kinds):
        return sum((line.amount for line in self.lines if line.kind in kinds), Decimal(0))


def round_off_of(amount, way):
    """What rounding this amount adds to it, below 0 when it is rounded down (BILL-6). 0 when there
    is nothing to round."""
    over = amount % ROUND_TO
    if not over or way == RoundTo.NONE:
        return Decimal(0)
    return -over if way == RoundTo.DOWN else ROUND_TO - over


# ---------------------------------------------------------------------------
# The final bill that is not made yet


def saved_charges(business, branch, booking):
    """The extra charges saved on a booking so far, by their kind (BILL-4)."""
    saved = ExtraCharge.objects.for_business(business).for_branch(branch).filter(booking=booking)
    return {Charge(one.charge): one.amount for one in saved}


def draft_lines(business, branch, booking, charges, gone_rows=()):
    """The lines of its final bill as they would be saved now, in the order of BILL-3."""
    lines = [
        FinalBillLine(
            kind=LineKind.RENT,
            category=line.item.category.name,
            name=line.item.name,
            pieces=line.pieces,
            price=line.rent,
        )
        for line in lines_of(business, branch, [booking])
    ]
    lines += [
        FinalBillLine(kind=LineKind.BORROWED, name=one.name, pieces=one.pieces, price=one.rent)
        for one in borrowed_of(business, branch, booking)
    ]
    # One that was emptied, or never typed, is on no bill.
    lines += [
        FinalBillLine(kind=LineKind.CHARGE, name=str(kind.label), amount=charges[kind])
        for kind in Charge
        if charges.get(kind)
    ]
    # An empty price is never read as 0: such a bill cannot be made (BILL-9).
    lines += [
        FinalBillLine(
            kind=LineKind(one.kind.value), name=one.name, pieces=one.pieces, price=one.price
        )
        for one in gone_rows
        if one.price is not None
    ]
    for place, line in enumerate(lines, start=1):
        line.business, line.branch, line.place = business, branch, place
        if line.pieces is not None:
            line.amount = line.pieces * line.price
    return lines


@dataclass(frozen=True)
class RoundOffWay:
    """One way to round the final bill, with the total it gives."""

    way: RoundTo
    total: Decimal
    is_picked: bool


@dataclass(frozen=True)
class Draft:
    """The final bill of a booking as it would be made now, with what a person typed."""

    booking: Booking
    sums: Sums
    round_to: RoundTo
    gone: Gone
    #: The items of which it takes out more pieces than are counted, each with how many (BILL-9).
    not_counted: dict
    #: The last final bill of this booking. When there is one it was cancelled.
    before: FinalBill | None
    #: The extra charges as they are saved now. The lines have what this person typed over them.
    saved: dict

    @property
    def mark(self):
        """Says what this bill holds, line by line, with its total. A page keeps it, and a save
        that comes with another one knows that something moved since the person saw the total
        (BILL-8). So does a page that was opened before another final bill was made and
        cancelled. The charges that are saved are in it too: one of them can move under the one
        that was typed over it, and then no line and no total says so."""
        held = [
            [
                [line.kind, line.name, line.pieces, str(line.price), str(line.amount)]
                for line in self.sums.lines
            ],
            str(self.sums.discount),
            str(self.sums.round_off),
            str(self.sums.total),
            str(self.before and self.before.pk),
            [[charge.value, str(amount)] for charge, amount in sorted(self.saved.items())],
        ]
        return hashlib.sha256(json.dumps(held).encode()).hexdigest()

    @property
    def in_the_way(self):
        """Why it cannot be made now, in words (BILL-7, BILL-9). The save asks here too."""
        if self.booking.status == Status.BILLED:
            return [_("Its final bill is made already.")]
        if self.booking.status != Status.BACK:
            said = _("It is %(status)s now. Its final bill is made once it is Back.")
            return [said % {"status": self.booking.get_status_display()}]
        said = []
        if names := self.gone.names_with_no_price:
            no_price = _("No price yet: %(names)s. Type what one costs first.")
            said.append(no_price % {"names": ", ".join(names)})
        said += [
            _(
                "%(item)s: the stock has %(pieces)s fewer than this bill takes out. Add them in "
                "Stock first, as found in a count."
            )
            % {"item": item.name, "pieces": floatformat(pieces, "0g")}
            for item, pieces in self.not_counted.items()
        ]
        if names := [line.name for line in self.sums.lines if line.amount > HIGHEST_AMOUNT]:
            too_high = _("The amount is too high for a bill: %(names)s. Check the price of one.")
            said.append(too_high % {"names": ", ".join(dict.fromkeys(names))})
        return said

    @property
    def discount_problem(self):
        """The discount is never more than the sum before it (BILL-5)."""
        if self.sums.discount <= self.sums.before_discount:
            return ""
        most = in_rupees(self.sums.before_discount)
        return _("The discount can be at most %(amount)s, all of the bill.") % {"amount": most}

    @property
    def round_off_ways(self):
        """What can be picked, each with its total. None when there is nothing to round."""
        amount = self.sums.before_round_off
        if amount < 0 or not amount % ROUND_TO:
            return []
        return [
            RoundOffWay(way, amount + round_off_of(amount, way), is_picked=way == self.round_to)
            for way in RoundTo
        ]


def draft_of(
    business,
    branch,
    booking,
    *,
    charges=None,
    discount=Decimal(0),
    round_to=RoundTo.NONE,
    gone=None,
):
    """The final bill as it would be made now. `charges` is what this person changed of the extra
    charges, by their kind; the others are as they are saved. `gone` is what is missing and broken,
    when the save has locked it already (lock_gone())."""
    if gone is None:
        gone = gone_of(business, branch, booking, with_prices=True)
    saved = saved_charges(business, branch, booking)
    lines = draft_lines(business, branch, booking, saved | (charges or {}), gone.rows)
    round_off = round_off_of(Sums(lines, discount).before_round_off, round_to)
    return Draft(
        booking=booking,
        sums=Sums(lines, discount, round_off),
        round_to=round_to,
        gone=gone,
        not_counted=more_than_owned(business, branch, gone.taken),
        before=last_cancelled(business, branch, booking),
        saved=saved,
    )


# ---------------------------------------------------------------------------
# The final bill that was made


def bill_that_counts(business, branch, booking):
    """The final bill of a booking, or None. It has at most one (BILL-7)."""
    bills = FinalBill.objects.for_business(business).for_branch(branch).counted()
    return bills.filter(booking=booking).select_related("made_by").first()


def cancelled_bills(business, branch, booking):
    """Its final bills that count no more, the newest first (BILL-13)."""
    bills = FinalBill.objects.for_business(business).for_branch(branch).cancelled()
    return list(
        bills.filter(booking=booking).select_related("cancelled_by").order_by("-made_at", "-pk")
    )


def last_cancelled(business, branch, booking):
    return next(iter(cancelled_bills(business, branch, booking)), None)


def saved_bill(business, branch, booking, key):
    """The final bill of this booking that a page already made, or None (docs/ARCHITECTURE.md,
    Saving once)."""
    # with cancelled: a form is used up also when the bill it made was cancelled.
    bills = FinalBill.objects.for_business(business).for_branch(branch)
    return bills.filter(booking=booking, pk=key).first()


def find_bill(business, branch, key):
    """A final bill, whether it counts or was cancelled, or not found."""
    # with cancelled: its number is on a paper that somebody holds, so its page still opens.
    bills = FinalBill.objects.for_business(business).for_branch(branch)
    return get_object_or_404(
        bills.select_related("booking__customer", "made_by", "cancelled_by"), pk=key
    )


def sums_of_bill(business, branch, bill):
    lines = FinalBillLine.objects.for_business(business).for_branch(branch)
    return Sums(list(lines.filter(bill=bill).order_by("place")), bill.discount, bill.round_off)


@dataclass(frozen=True)
class BillPaper:
    """Everything the page and the paper of a final bill show (PAPER-14), from its own copy
    (BILL-11). What was paid since, and the balance, are those of now."""

    bill: FinalBill
    #: What it adds up to, and what was paid. Nothing was paid on a bill that was cancelled.
    so_far: MoneySoFar
    #: The business as it was when the bill was made (PAPER-3).
    details: BusinessDetails
    #: The payments that count, by the day they were paid. None on a cancelled bill: they are the
    #: booking's, and it stays only as it was.
    payments: list

    @property
    def sums(self):
        return self.so_far.sums

    @property
    def is_due(self):
        """Whether something is still to pay. Nothing is on a bill that was cancelled."""
        return self.bill.cancelled_at is None and self.so_far.to_pay > 0

    @property
    def is_open(self):
        """Whether its money still has a next step: something to pay, or to give back."""
        return self.is_due or self.so_far.above > 0

    @property
    def categories(self):
        """Each category with its lines, in the order they were printed."""
        rent = [line for line in self.sums.lines if line.kind == LineKind.RENT]
        return [
            (category, list(of_it))
            for category, of_it in groupby(rent, key=lambda line: line.category)
        ]

    @property
    def borrowed(self):
        return [line for line in self.sums.lines if line.kind == LineKind.BORROWED]

    @property
    def file_name(self):
        # In plain letters whatever the language of the page (PAPER-7), so not translated.
        return named_file([self.bill.customer], f"Final bill {self.bill.number}")


def bill_paper(business, branch, bill):
    payments = [] if bill.cancelled_at else payments_of(business, branch, bill.booking)
    return BillPaper(
        bill=bill,
        so_far=MoneySoFar(sums_of_bill(business, branch, bill), paid_by(payments), is_billed=True),
        details=details_of(business, at=bill.made_at),
        payments=payments,
    )


# ---------------------------------------------------------------------------
# What was paid, and the balance


def paid_on_each(business, branch, bookings):
    """What was paid on each of these bookings so far, by its key, less what was given back, kept
    or moved. One with no payment is not there."""
    payments = Payment.objects.for_business(business).for_branch(branch).counted()
    keys = [booking.pk for booking in bookings]
    sums = payments.filter(booking__in=keys).values_list("booking", "kind").annotate(Sum("amount"))
    paid = defaultdict(Decimal)
    for booking, kind, amount in sums:
        paid[booking] += -amount if kind in TAKES else amount
    return dict(paid)


def balance_on_each(business, branch, bookings):
    """The balance of each of these bookings that has a final bill, by its key (BILL-17): the bill,
    less what was paid, with two queries however many there are. Below 0 is money to give back
    (BILL-21)."""
    billed = billed_on_each(business, branch, bookings)
    paid = paid_on_each(business, branch, bookings)
    return {booking: total - paid.get(booking, Decimal(0)) for booking, total in billed.items()}


def billed_on_each(business, branch, bookings):
    """The total of the final bill of each of these bookings that has one, by its key. PostgreSQL
    adds up the lines, because a list has many; a test holds that it equals the bill's own page."""
    keys = [booking.pk for booking in bookings]
    bills = FinalBill.objects.for_business(business).for_branch(branch).counted()
    lines = FinalBillLine.objects.for_business(business).for_branch(branch)
    billed = (
        lines.filter(bill__in=bills.filter(booking__in=keys))
        .values_list("bill__booking", "bill__discount", "bill__round_off")
        .annotate(Sum("amount"))
    )
    return {
        booking: amount - discount + round_off for booking, discount, round_off, amount in billed
    }


def received_between(business, branch, first, last):
    """The money that came in on these days, less what was given back on them, by the day it was
    paid. Money kept or moved came in before, as a payment, so it is no money received (BILL-23)."""
    payments = Payment.objects.for_business(business).for_branch(branch).counted()
    sums = payments.filter(paid_on__gte=first, paid_on__lte=last).aggregate(
        came=Sum("amount", filter=Q(kind=Kind.RECEIVED), default=Decimal(0)),
        went=Sum("amount", filter=Q(kind=Kind.GIVEN_BACK), default=Decimal(0)),
    )
    return sums["came"] - sums["went"]


def paid_by(payments):
    """What these payments of one booking come to, less what was given back, kept or moved."""
    return sum((payment.paid for payment in payments), Decimal(0))


def payments_of(business, branch, booking):
    """The payments of a booking that count, by the day they were paid."""
    payments = Payment.objects.for_business(business).for_branch(branch).counted()
    rows = list(payments.filter(booking=booking).order_by("paid_on", "made_at", "pk"))
    return _with_the_other_booking(business, branch, booking, rows)


def _with_the_other_booking(business, branch, booking, payments):
    """The same rows of this booking. Each that was moved knows the booking on its other side."""
    moves = [one for one in payments if one.kind in (Kind.MOVED_OUT, Kind.MOVED_IN)]
    if not moves:
        return payments
    # with corrected: both rows of a move are marked together, and the page shows a marked one too.
    rows = Payment.objects.for_business(business).for_branch(branch)
    others = rows.filter(send_key__in=[one.send_key for one in moves]).exclude(booking=booking)
    with_it = {one.send_key: one.booking for one in others.select_related("booking")}
    for one in moves:
        one.moved_with = with_it.get(one.send_key)
    return payments


@dataclass(frozen=True)
class MoneySoFar:
    """What a booking owes, and what was paid on it."""

    #: Of its final bill, or of its rent and the charges saved so far.
    sums: Sums
    paid: Decimal
    #: Whether the final bill is made. What is to pay is then its balance.
    is_billed: bool

    @property
    def balance(self):
        return self.sums.total - self.paid

    @property
    def to_pay(self):
        """What is still to pay, and 0 when more was paid."""
        return max(self.balance, Decimal(0))

    @property
    def above(self):
        """What was paid above it. Before the final bill that is fine: nothing is final yet
        (BILL-18). After it, it waits to be given back (BILL-21)."""
        return max(-self.balance, Decimal(0))


def money_so_far(business, branch, booking):
    bill = bill_that_counts(business, branch, booking)
    paid = paid_on_each(business, branch, [booking]).get(booking.pk, Decimal(0))
    return MoneySoFar(_sums_so_far(business, branch, booking, bill), paid, bill is not None)


def _sums_so_far(business, branch, booking, bill):
    """What is missing or broken is on no sum before the final bill: it can still come back
    (GODOWN-20)."""
    if bill:
        return sums_of_bill(business, branch, bill)
    charges = saved_charges(business, branch, booking)
    return Sums(draft_lines(business, branch, booking, charges))


# ---------------------------------------------------------------------------
# What waits to be done about it


@dataclass(frozen=True)
class OpenBalance:
    """A Billed booking that is not paid to the last rupee: something is still to pay, or there is
    money to give back."""

    booking: Booking
    billed: Decimal
    paid: Decimal

    @property
    def balance(self):
        return self.billed - self.paid


def open_balances(business, branch):
    """Every such booking of this branch, the oldest event first. Most bookings are paid, so only
    the others are read whole."""
    bookings = Booking.objects.for_business(business).for_branch(branch)
    every = list(bookings.filter(status=Status.BILLED).only("pk"))
    billed = billed_on_each(business, branch, every)
    paid = paid_on_each(business, branch, every)
    still_open = [key for key, total in billed.items() if total != paid.get(key, Decimal(0))]
    return [
        OpenBalance(booking, billed[booking.pk], paid.get(booking.pk, Decimal(0)))
        for booking in _with_customer(bookings.filter(pk__in=still_open))
    ]


def _with_customer(bookings):
    return bookings.select_related("customer").order_by("first_day", "number")


def balances_due(business, branch, balances=None):
    """Those where something is still to pay, the oldest event first (BILL-24). Money to give back
    on another booking is not taken off. Accounts and the Overview both ask here. `balances` is what
    open_balances() said, when the caller knows it already."""
    if balances is None:
        balances = open_balances(business, branch)
    return [one for one in balances if one.balance > 0]


@dataclass(frozen=True)
class WaitingMoney:
    """A booking with money that waits until all of it is given back, kept or moved (BILL-21,
    BILL-22)."""

    booking: Booking
    amount: Decimal
    #: An estimate, also a cancelled one: the page calls it that (BOOK-22).
    was_never_booked: bool = False

    @property
    def why(self):
        if self.booking.status == Status.BILLED:
            return _("Paid too much")
        if self.booking.status == Status.CANCELLED:
            return _("Cancelled")
        return _("Date passed")


def came_to_nothing(booking, now):
    """Whether nothing came of it: it was cancelled, or it is an estimate whose date has passed. All
    of its money waits then (BILL-22)."""
    if booking.status == Status.ESTIMATE:
        return booking.date_has_passed(now)
    return booking.status == Status.CANCELLED


def can_be_kept(booking):
    """Only what was cancelled is never booked again (BOOK-22), so only its money is kept (BILL-23).
    An estimate can still get a later day, and what was kept would then be asked for twice. Money
    paid above a final bill is the customer's (BILL-21)."""
    return booking.status == Status.CANCELLED


def money_to_give_back(business, branch, now, balances=None):
    """The bookings of this branch with money to give back, keep or move, the oldest event first,
    each with how much still waits. Accounts and the Overview both ask here. `balances` is as in
    balances_due()."""
    if balances is None:
        balances = open_balances(business, branch)
    above = [WaitingMoney(one.booking, -one.balance) for one in balances if one.balance < 0]
    paid_on = Payment.objects.for_business(business).for_branch(branch).counted().values("booking")
    bookings = Booking.objects.for_business(business).for_branch(branch)
    ended = [
        one
        for one in _with_customer(
            bookings.filter(status__in=(Status.CANCELLED, Status.ESTIMATE), pk__in=paid_on)
        )
        if came_to_nothing(one, now)
    ]
    paid = paid_on_each(business, branch, ended)
    estimates = never_booked(business, branch, ended)
    # The last payment of one can be corrected between the two reads. Then nothing waits on it.
    left = [
        WaitingMoney(one, amount, one.pk in estimates)
        for one in ended
        if (amount := paid.get(one.pk, Decimal(0))) > 0
    ]
    return sorted([*above, *left], key=lambda one: (one.booking.first_day, one.booking.number))


def waits_on(business, branch, booking, now, *, back=Decimal(0)):
    """How much of the money on one booking waits to be given back, kept or moved: what is left on
    one that came to nothing, or what was paid above a final bill. 0 on every other booking, because
    nothing is final yet. `back` is money that would come back to it first, when what was given back
    or kept is corrected (BILL-26)."""
    if came_to_nothing(booking, now):
        paid = paid_on_each(business, branch, [booking]).get(booking.pk, Decimal(0))
        return max(paid + back, Decimal(0))
    balance = balance_on_each(business, branch, [booking]).get(booking.pk)
    if balance is None:
        return Decimal(0)
    return max(back - balance, Decimal(0))


@dataclass(frozen=True)
class TakesMoney:
    """A booking that money can be moved to."""

    booking: Booking
    #: What is still to pay on its final bill. None before it: then it takes any amount.
    balance: Decimal | None


def bookings_that_take_money(business, branch, booking, now):
    """The other bookings of this customer that money of this one can be moved to, the oldest event
    first (BILL-21, BILL-22): not a cancelled one, nor one that is paid (BILL-18), nor an estimate
    whose date has passed."""
    bookings = Booking.objects.for_business(business).for_branch(branch)
    others = [
        one
        for one in _with_customer(
            bookings.filter(customer=booking.customer_id)
            .exclude(pk=booking.pk)
            .exclude(status=Status.CANCELLED)
        )
        if one.status != Status.ESTIMATE or not one.date_has_passed(now)
    ]
    balances = balance_on_each(business, branch, others)
    return [
        TakesMoney(one, balances.get(one.pk))
        for one in others
        if one.pk not in balances or balances[one.pk] > 0
    ]


# ---------------------------------------------------------------------------
# The Money card of a booking's page


@dataclass(frozen=True)
class PaymentRow:
    """A payment on the page of its booking, with a new key for the form that corrects it."""

    payment: Payment
    correct_key: uuid.UUID
    #: Whether it makes the sum of the card smaller.
    with_minus: bool


@dataclass(frozen=True)
class MoneyOfABooking:
    """The money on the page of one booking."""

    so_far: MoneySoFar
    #: Its final bill, or None.
    bill: FinalBill | None
    #: Those that count, by the day they were paid.
    rows: list
    #: Every payment as it was typed, the corrected ones too, each with the right one after it.
    every: list
    #: The key of the next payment's form.
    new_key: uuid.UUID
    #: A cancelled booking owes nothing, nor does an estimate whose date has passed, also when
    #: nothing was paid on it. Its card then adds up only what was paid, and what it came to before
    #: stands outside that sum (BOOK-21, BILL-22).
    came_to_nothing: bool
    #: A cancelled booking takes no payment, nor does a final bill that is paid (BILL-14, BILL-18).
    takes_payment: bool
    #: Its extra charges can be typed, and its final bill cannot be made yet (BILL-4).
    waits_for_its_bill: bool
    #: What its borrowed items cost us, and what is left of the rent and the charges (BORROW-6).
    #: None when nothing was borrowed.
    borrowed: RentAndCost | None

    @property
    def is_rent_alone(self):
        """Nothing is added to the rent or taken off it yet, so the rent is the whole sum."""
        return not (self.rows or self.bill or self.so_far.sums.charges)

    @property
    def corrected_count(self):
        return sum(payment.corrected_at is not None for payment in self.every)

    @property
    def has_left(self):
        """Whether some of what was paid was given back, kept or moved."""
        return any(row.payment.takes for row in self.rows)

    @property
    def waits(self):
        """How much of what was paid still waits to be given back, kept or moved, on a booking that
        came to nothing (BILL-22). The next step of a Billed one says what waits on it."""
        return max(self.so_far.paid, Decimal(0)) if self.came_to_nothing else Decimal(0)


def money_of(business, branch, booking, now):
    # with corrected: the page shows the wrong ones too, marked. What counts is picked below.
    payments = Payment.objects.for_business(business).for_branch(branch)
    typed = (
        payments.filter(booking=booking)
        .select_related("made_by", "corrected_by")
        .order_by("made_at", "pk")
    )
    every = _with_the_right_one_after(
        _with_the_other_booking(business, branch, booking, list(typed))
    )
    counted = [payment for payment in every if payment.corrected_at is None]
    is_over = came_to_nothing(booking, now)
    bill = bill_that_counts(business, branch, booking)
    sums = _sums_so_far(business, branch, booking, bill)
    so_far = MoneySoFar(sums, paid_by(counted), bill is not None)
    return MoneyOfABooking(
        so_far=so_far,
        bill=bill,
        rows=[
            # From the rent, what was paid is taken off. On its own it adds up.
            PaymentRow(payment, uuid.uuid7(), with_minus=payment.takes == is_over)
            for payment in sorted(counted, key=lambda one: one.paid_on)
        ],
        every=every,
        new_key=uuid.uuid7(),
        came_to_nothing=is_over,
        takes_payment=booking.status != Status.CANCELLED and not (bill and not so_far.to_pay),
        waits_for_its_bill=booking.status in TAKES_CHARGES and booking.status != Status.BACK,
        borrowed=_left_after_the_cost(business, branch, booking, sums),
    )


def _left_after_the_cost(business, branch, booking, sums):
    borrowed = borrowed_of(business, branch, booking)
    if not borrowed:
        return None
    lines = [line for line in sums.lines if line.kind == LineKind.RENT]
    return rent_and_cost(lines, borrowed, charges=sums.charges)


def _with_the_right_one_after(payments):
    """The payments in this order, with what corrected a wrong one right after it (BILL-19)."""
    of_a_form = defaultdict(list)
    for payment in payments:
        of_a_form[payment.send_key].append(payment)
    beside = {payment.corrected_key for payment in payments if payment.corrected_key}

    def in_line(payment):
        yield payment
        for right in of_a_form.get(payment.corrected_key, []):
            yield from in_line(right)

    first = [payment for payment in payments if payment.send_key not in beside]
    return [one for payment in first for one in in_line(payment)]


def payments_of_form(business, branch, booking, key):
    """What the form with this key already saved on this booking, or nothing (docs/ARCHITECTURE.md,
    Saving once)."""
    # with corrected: a form is used up also when what it saved was wrong.
    payments = Payment.objects.for_business(business).for_branch(branch)
    saved = list(payments.filter(booking=booking, send_key=key).order_by("pk"))
    return _with_the_other_booking(business, branch, booking, saved)


def find_payment(business, branch, key):
    """Money that was received, whether it was corrected or not."""
    # with corrected: an old page can still lead to one that somebody corrected meanwhile.
    payments = Payment.objects.for_business(business).for_branch(branch)
    return get_object_or_404(
        payments.select_related("booking__customer", "made_by", "corrected_by"),
        pk=key,
        kind=Kind.RECEIVED,
    )


def find_taken(business, branch, key):
    """Money that was given back, kept or moved, whether it was corrected or not. Of a move, either
    of its two rows."""
    # with corrected: as in find_payment().
    payments = Payment.objects.for_business(business).for_branch(branch)
    return get_object_or_404(
        payments.exclude(kind=Kind.RECEIVED).select_related(
            "booking__customer", "made_by", "corrected_by"
        ),
        pk=key,
    )


def with_the_other_booking(business, branch, payment):
    """One row of find_taken(). Of a move it knows the booking on its other side."""
    return _with_the_other_booking(business, branch, payment.booking, [payment])[0]


def rows_of_the_same_save(business, branch, payment):
    """This row of find_taken(), and of a move the other one too: they are saved and corrected
    together (BILL-23, BILL-26)."""
    # with corrected: both are marked in one save, and a second tap finds them so.
    payments = Payment.objects.for_business(business).for_branch(branch)
    return list(
        payments.filter(send_key=payment.send_key)
        .select_related("booking", "corrected_by")
        .order_by("pk")
    )


def taken_from(business, branch, booking):
    """What was given back, kept or moved out of a booking and counts, by its day."""
    return [one for one in payments_of(business, branch, booking) if one.takes]
