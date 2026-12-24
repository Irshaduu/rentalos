"""Shared by the tests of the bills."""

import uuid
from decimal import Decimal

import pytest

from apps.bills.models import FinalBill, FinalBillLine, Payment, Way
from apps.bills.selectors import (
    balance_on_each,
    bill_that_counts,
    draft_of,
    money_of,
    paid_on_each,
    sums_of_bill,
    waits_on,
)
from apps.bills.services import (
    Part,
    add_payment,
    cancel_final_bill,
    correct_payment,
    correct_taken,
    give_money_back,
    keep_money,
    make_final_bill,
    move_money,
    save_charges,
)
from apps.bookings.tests.conftest import NOW, Office, on
from apps.godown.services import mark_found
from apps.godown.tests.conftest import Yard
from apps.stock.models import CountChange, Why
from apps.stock.services import change_count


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

    def money_back(self, booking, part, *, key=None, day=12, now=NOW):
        """Money that went back to the customer on this day of December."""
        asked = (*self.place, booking.pk, key or uuid.uuid7(), self.person)
        return give_money_back(*asked, part=part, paid_on=on(day), now=now)

    def keep(self, booking, amount, *, key=None, now=NOW):
        asked = (*self.place, booking.pk, key or uuid.uuid7(), self.person)
        return keep_money(*asked, amount=Decimal(amount), now=now)

    def move(self, booking, to, amount, *, key=None, now=NOW):
        asked = (*self.place, booking.pk, key or uuid.uuid7(), self.person)
        return move_money(*asked, amount=Decimal(amount), to_key=to.pk, now=now)

    def take_back(self, row, *, why="amount", key=None, now=NOW, **more):
        """Corrects money that was given back, kept or moved."""
        asked = (*self.place, row.pk, key or uuid.uuid7(), self.person)
        return correct_taken(*asked, why=why, now=now, **more)

    def waits(self, booking, now=NOW):
        return waits_on(*self.place, self.saved(booking), now)

    def payments(self, booking):
        """Every row of this booking, in the order they were typed."""
        rows = Payment.objects.for_business(self.business).for_branch(self.branch)
        return list(rows.filter(booking=booking).order_by("made_at", "pk"))

    def paid(self, booking):
        """What was paid so far, from the rows as they are saved."""
        return paid_on_each(*self.place, [booking]).get(booking.pk, 0)

    def money(self, booking, now=NOW):
        return money_of(*self.place, booking, now)


@pytest.fixture
def desk(db):
    return Desk()


@pytest.fixture
def booking(desk):
    """A booking with a rent of 10,000."""
    return desk.booked({desk.item(100, rent=Decimal("250.00")): 40})


class Till(Desk, Yard):
    """The office, its godown and its Accountant: a booking from its load to a balance of 0, through
    the real services."""

    def back(self, pieces, differs=None, **more):
        """A booking that is counted. `differs` is what did not all come back, by name: (back,
        broken)."""
        booking = self.booked(pieces, **more)
        self.leaves(booking)
        self.counted(booking, differs)
        return self.saved(booking)

    def charge(self, booking, **charges):
        amounts = {charge: Decimal(amount) for charge, amount in charges.items()}
        return save_charges(*self.place, booking.pk, charges=amounts)

    def draft(self, booking, **typed):
        """The bill as the page shows it, with what is typed."""
        return draft_of(*self.place, self.saved(booking), **self._typed(typed))

    def bill(self, booking, *, key=None, seen=None, now=NOW, **typed):
        """Makes the final bill as the page does, with the total that the person saw."""
        typed = self._typed(typed)
        return make_final_bill(
            *self.place,
            booking.pk,
            key or uuid.uuid7(),
            self.person,
            seen=self.draft(booking, **typed).mark if seen is None else seen,
            now=now,
            **typed,
        )

    @staticmethod
    def _typed(typed):
        typed = dict(typed)
        if "discount" in typed:
            typed["discount"] = Decimal(typed["discount"])
        if "charges" in typed:
            typed["charges"] = {one: Decimal(amount) for one, amount in typed["charges"].items()}
        return typed

    def cancel_bill(self, bill, why="amount", now=NOW, **more):
        return cancel_final_bill(*self.place, bill.pk, self.person, why=why, now=now, **more)

    def the_bill(self, booking):
        return bill_that_counts(*self.place, booking)

    def bills(self, booking):
        """Every bill of this booking, in the order they were made."""
        bills = FinalBill.objects.for_business(self.business).filter(booking=booking)
        return list(bills.order_by("made_at", "pk"))

    def lines(self, bill):
        """Each line of a saved bill: its kind, its name, its pieces, its price and its amount."""
        lines = FinalBillLine.objects.for_business(self.business).filter(bill=bill)
        return [
            (line.kind, line.name, line.pieces, line.price, line.amount)
            for line in lines.order_by("place")
        ]

    def total(self, bill):
        return sums_of_bill(*self.place, bill).total

    def balance(self, booking):
        """None before its final bill."""
        return balance_on_each(*self.place, [booking]).get(booking.pk)

    def found(self, booking, name, pieces, *, key=None, row=None, now=NOW):
        row = row or self.charged_row(booking, name)
        return mark_found(
            *self.place, row.pk, key or uuid.uuid7(), self.person, pieces=pieces, now=now
        )

    def add_to_stock(self, item, pieces):
        """Pieces that a person found in a count."""
        change = {"item": item, "pieces": pieces, "why": Why.FOUND}
        return change_count(*self.place, uuid.uuid7(), self.person, **change)

    def counts_of_item(self, item):
        """Every change of its count, the first one first: why, how many, and its note."""
        changes = CountChange.objects.for_business(self.business).filter(item=item)
        return [(one.why, one.pieces, one.note) for one in changes.order_by("pk")]


@pytest.fixture
def till(db):
    return Till()
