"""Shared by the tests of the bills."""

import uuid
from decimal import Decimal

import pytest

from apps.bills.models import Payment, Way
from apps.bills.selectors import money_of, paid_on_each
from apps.bills.services import Part, add_payment, correct_payment
from apps.bookings.tests.conftest import NOW, Office, on


def cash(amount, reference=""):
    return Part(Way.CASH, Decimal(amount), reference)


def upi(amount, reference=""):
    return Part(Way.UPI, Decimal(amount), reference)


def cheque(amount, reference=""):
    return Part(Way.CHEQUE, Decimal(amount), reference)


class Desk(Office):
    """An office whose Accountant takes the money, through the real services."""

    def pay(self, booking, *parts, key=None, day=12, now=NOW):
        """Money received for a booking on this day of December."""
        return add_payment(
            *self.place,
            booking.pk,
            key or uuid.uuid7(),
            self.person,
            parts=parts,
            paid_on=on(day),
            now=now,
        )

    def correct(self, payment, *parts, why="amount", key=None, day=12, now=NOW, **more):
        """The right payment in the place of a wrong one, or none for a reason that takes it off."""
        return correct_payment(
            *self.place,
            payment.pk,
            key or uuid.uuid7(),
            self.person,
            why=why,
            parts=parts,
            paid_on=on(day) if parts else None,
            now=now,
            **more,
        )

    def payments(self, booking):
        """Every row of this booking, in the order they were typed."""
        rows = Payment.objects.for_business(self.business).for_branch(self.branch)
        return list(rows.filter(booking=booking).order_by("made_at", "pk"))

    def paid(self, booking):
        """What was paid so far, from the rows as they are saved."""
        return paid_on_each(*self.place, [booking]).get(booking.pk, 0)

    def money(self, booking):
        return money_of(*self.place, booking)


@pytest.fixture
def desk(db):
    return Desk()


@pytest.fixture
def booking(desk):
    """A booking with a rent of 10,000."""
    return desk.booked({desk.item(100, rent=Decimal("250.00")): 40})
