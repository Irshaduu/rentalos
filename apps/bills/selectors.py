"""Reads the money of the bookings: what was paid, and what is still to pay (BILL-2).

Everything is worked out from the rows each time, and nothing is stored (ADR-0024).
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Sum
from django.shortcuts import get_object_or_404

from apps.bills.models import TAKES, Kind, Payment
from apps.bookings.models import Status
from apps.bookings.selectors import sums_of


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


@dataclass(frozen=True)
class MoneySoFar:
    """The rent of a booking, and what was paid on it before its final bill."""

    rent: Decimal
    paid: Decimal

    @property
    def to_pay(self):
        """What is still to pay, and 0 when more was paid."""
        return max(self.rent - self.paid, Decimal(0))

    @property
    def above(self):
        """What was paid above the rent. Before the final bill that is fine: nothing is final yet
        (BILL-18)."""
        return max(self.paid - self.rent, Decimal(0))


def money_so_far(business, branch, booking):
    rent = sums_of(business, branch, [booking])[booking.pk].rent
    paid = paid_on_each(business, branch, [booking]).get(booking.pk, Decimal(0))
    return MoneySoFar(rent, paid)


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
    #: Those that count, by the day they were paid.
    rows: list
    #: Every payment as it was typed, the corrected ones too, each with the right one after it.
    every: list
    #: The key of the next payment's form.
    new_key: uuid.UUID
    #: A cancelled booking owes nothing. Its card then adds up only what was paid (BOOK-21).
    owes_no_rent: bool

    @property
    def corrected_count(self):
        return sum(payment.corrected_at is not None for payment in self.every)


def money_of(business, branch, booking):
    # with corrected: the page shows the wrong ones too, marked. What counts is picked below.
    payments = Payment.objects.for_business(business).for_branch(branch)
    every = _with_the_right_one_after(
        payments.filter(booking=booking)
        .select_related("made_by", "corrected_by")
        .order_by("made_at", "pk")
    )
    counted = [payment for payment in every if payment.corrected_at is None]
    owes_no_rent = booking.status == Status.CANCELLED and bool(counted)
    rent = sums_of(business, branch, [booking])[booking.pk].rent
    return MoneyOfABooking(
        so_far=MoneySoFar(rent, sum((payment.paid for payment in counted), Decimal(0))),
        rows=[
            # From the rent, what was paid is taken off. On its own it adds up.
            PaymentRow(payment, uuid.uuid7(), with_minus=payment.takes == owes_no_rent)
            for payment in sorted(counted, key=lambda one: one.paid_on)
        ],
        every=every,
        new_key=uuid.uuid7(),
        owes_no_rent=owes_no_rent,
    )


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
    return list(payments.filter(booking=booking, send_key=key).order_by("pk"))


def find_payment(business, branch, key):
    """Money that was received, whether it was corrected or not."""
    # with corrected: an old page can still lead to one that somebody corrected meanwhile.
    payments = Payment.objects.for_business(business).for_branch(branch)
    return get_object_or_404(
        payments.select_related("booking__customer", "made_by", "corrected_by"),
        pk=key,
        kind=Kind.RECEIVED,
    )
