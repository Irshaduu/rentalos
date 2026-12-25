"""Any mix of stories, from the first call to the last rupee: after every step the stock, the pieces
that are held and the balances equal their rows (docs/rules/godown.md and docs/rules/bills.md).

Bookings are made, booked, changed and called off, leave the godown in one trip or two, come back
with some of it missing or broken, get their bills and are paid, by chance and through the real
services. Now and then a step comes at the wrong time, and is refused. After each of them all of it
is counted by hand from the rows: the slow count of Yard (apps/godown/tests/conftest.py), and the
two below.

It is Saturday 12 December 2026, 10 in the morning. The date of some estimates has passed by then:
they were made a week before, with an advance.
"""

import random
import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.bills.models import Charge, Kind, RoundTo
from apps.bills.selectors import bookings_that_take_money, money_to_give_back
from apps.bills.tests.conftest import cash, upi
from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at, on
from apps.godown.models import GoneKind, GoneStep, Step
from apps.godown.selectors import Counted, gone_of, times_given_back
from apps.godown.services import give_back, set_borrowed_price, undo_give_back
from apps.godown.tests.conftest import name_of

pytestmark = pytest.mark.django_db

FOUNTAIN = {"name": "Fountain", "lender": "Lotus Events", "pieces": 3, "rent": Decimal(900)}
#: A third of a rupee, so an amount that is rounded somewhere shows.
RENT = Decimal("33.35")
PIECES = 40
BOOKINGS = 5
#: A story goes on until every kind of step was done, and at least as long as this.
STEPS = 120
#: If it is not there by then, some step is always refused.
TOO_LONG = 600


class Story:
    """What can happen next, and what the shelves must hold after it. A step is about one booking,
    and picks the rest by chance."""

    def __init__(self, till, pick):
        self.till, self.pick = till, pick
        #: Every item with the pieces a person ever counted of it.
        self.counted = {
            till.item(PIECES, name=f"Item {number}", rent=RENT): PIECES for number in range(3)
        }
        self.bookings = []
        self.done = set()

    # The office

    def new(self, booking=None):
        items = self.pick.sample(list(self.counted), 2)
        booking = self.till.make(
            {item: self.pick.randint(3, 9) for item in items},
            self.pick.randint(14, 22),
            booked=self.pick.random() < 0.6,
            borrowed={uuid.uuid7(): FOUNTAIN} if self.pick.random() < 0.6 else None,
        )
        self.bookings.append(booking)

    def new_and_passed(self, booking=None):
        """An estimate for a day of this week that nobody booked. So its advance waits (BILL-22)."""
        item, day = self.pick.choice(list(self.counted)), self.pick.randint(8, 11)
        estimate = self.till.make({item: self.pick.randint(3, 9)}, day, now=at(5, 9))
        self.till.pay(estimate, cash(900), day=5, now=at(5, 10))
        self.bookings.append(estimate)

    @staticmethod
    def has_passed(booking):
        return booking.status == Status.ESTIMATE and booking.first_day < on(12)

    def give_a_later_day(self, booking):
        """Then it can be booked again, and its money waits no more."""
        day = on(self.pick.randint(14, 22))
        self.till.change(booking, changes={"first_day": day, "last_day": day})

    def take_from_a_passed_one(self, booking):
        self.pick.choice([self.give_money_back, self.move])(booking)

    def book(self, booking):
        self.till.book(booking)

    def change(self, booking):
        """More pieces of an item, fewer, or none. Once it is Out, more wait for a second trip."""
        item = self.pick.choice(list(self.counted))
        was, _out = self.till.parts(booking).get(item.name, (0, 0))
        self.till.change(booking, pieces={item.pk: Edit(was, self.pick.randint(0, 12))})

    def call_off(self, booking):
        """Half of the time soon after an advance, so its money waits."""
        if self.pick.random() < 0.5:
            self.pay(booking)
        self.till.cancel(booking)

    # The godown

    def leave(self, booking):
        """Sometimes with other pieces than were booked."""
        names = [name_of(part) for part in self.till.load(booking).parts]
        self.till.leaves(booking, {self.pick.choice(names): self.pick.randint(0, 9)})

    def undo_leave(self, booking):
        self.till.undo(booking, out=self.pick.choice(self.till.outs(booking)))

    def count(self, booking):
        counts = {}
        for key, line in self.till.counts(booking).items():
            back = self.pick.randint(max(line.sent - 3, 0), line.sent)
            counts[key] = Counted(line.sent, back, self.pick.randint(0, min(back, 2)))
        self.till.counted(booking, counts=counts)

    def come_back(self, booking):
        rows = gone_of(*self.till.place, booking).rows
        row = self.pick.choice([one.row for one in rows if one.kind == GoneKind.MISSING])
        whole, broken = self.pick.randint(0, 2), self.pick.randint(0, 1)
        self.till.came_back(booking, "", whole=whole, broken=broken, row=row)

    def find(self, booking):
        row = self.pick.choice(gone_of(*self.till.place, booking).charged).row
        self.till.found(booking, "", self.pick.randint(1, 2), row=row)

    def undo_come_back(self, booking):
        times = [one for one in self.till.times_back(booking) if not one.found]
        self.till.undo_came_back(self.pick.choice(times).first)

    def undo_find(self, booking):
        times = [one for one in self.till.times_back(booking) if one.found]
        self.till.undo_came_back(self.pick.choice(times).first)

    def give_back(self, booking):
        fountain = self.fountain(booking)
        pieces, key = self.pick.randint(1, 2), uuid.uuid7()
        give_back(*self.till.place, fountain.pk, key, self.till.person, pieces=pieces)

    def fountain(self, booking):
        """Or an IndexError when it has none."""
        return self.pick.choice(
            [one for one in self.till.rows(booking) if name_of(one) == "Fountain"]
        )

    def undo_give_back(self, booking):
        given = self.pick.choice(times_given_back(*self.till.place, booking))
        undo_give_back(*self.till.place, given.pk, self.till.person)

    def add_or_lose(self, booking=None):
        """A person counts the shelves."""
        item, pieces = self.pick.choice(list(self.counted)), self.pick.randint(1, 3)
        if self.pick.random() < 0.5:
            self.till.lose(item, pieces)
            pieces = -pieces
        else:
            self.till.add_to_stock(item, pieces)
        self.counted[item] += pieces

    # The money

    def price(self, booking):
        fountain = self.fountain(booking)
        price = Decimal(self.pick.randint(1, 9000))
        set_borrowed_price(*self.till.place, fountain.pk, self.till.person, price=price)

    def charge(self, booking):
        self.till.charge(booking, **{self.pick.choice(Charge.values): self.pick.randint(0, 900)})

    def bill(self, booking):
        charges = {self.pick.choice(Charge.values): self.pick.randint(0, 900)}
        round_to = self.pick.choice(list(RoundTo))
        self.till.bill(booking, charges=charges, discount=5, round_to=round_to)

    def cancel_bill(self, booking):
        self.till.cancel_bill(self.pick.choice(self.till.bills(booking)))

    def pay(self, booking):
        parts = [cash(self.pick.randint(1, 900)), upi(self.pick.randint(1, 900))]
        self.till.pay(booking, *parts[: self.pick.randint(1, 2)])

    def correct(self, booking):
        rows = self.till.payments(booking)
        payment = self.pick.choice([one for one in rows if one.kind == Kind.RECEIVED])
        if self.pick.random() < 0.3:
            self.till.correct(payment, why="typed_twice")
        else:
            self.till.correct(payment, cash(self.pick.randint(1, 900)))

    def give_money_back(self, booking):
        self.till.money_back(booking, cash(self.pick.randint(1, 900)))

    def keep(self, booking):
        self.till.keep(booking, self.pick.randint(1, 900))

    def move(self, booking):
        """Half of the time the other one is called off soon after, and its money goes back."""
        others = bookings_that_take_money(*self.till.place, booking, NOW)
        to = self.pick.choice(others).booking
        self.till.move(booking, to, self.pick.randint(1, 900))
        if to.status in (Status.ESTIMATE, Status.BOOKED) and self.pick.random() < 0.5:
            self.till.cancel(to)
            self.till.money_back(to, cash(self.till.waits(to)))

    def take_back(self, booking):
        """Money that was given back, kept or moved was a mistake."""
        rows = self.till.payments(booking)
        taken = self.pick.choice([one for one in rows if one.kind != Kind.RECEIVED])
        self.till.take_back(taken)

    def take_back_what_went_on(self, booking):
        """A move cannot be taken back once its money left the other booking (BILL-27). It is always
        refused, so to have tried it is enough."""
        moved = [
            one
            for other in self.bookings
            for one in self.till.payments(other)
            if one.kind == Kind.MOVED_IN and one.corrected_at is None
            if one.amount > self.till.paid(other)
        ]
        wrong = self.pick.choice(moved)
        self.done.add(Story.take_back_what_went_on)
        self.till.take_back(wrong)

    #: What usually comes next, by where a booking is.
    USUAL = {
        Status.ESTIMATE: (book, book, book, change, call_off),
        Status.BOOKED: (leave, leave, leave, change, charge, pay, pay, call_off),
        Status.OUT: (count, count, count, leave, undo_leave, change, change, charge),
        Status.BACK: (
            *(count, come_back, come_back, undo_come_back, give_back, undo_give_back),
            *(price, price, charge, bill, bill, bill, pay),
        ),
        Status.BILLED: (
            *(find, find, undo_find, undo_come_back, cancel_bill, cancel_bill, pay, pay),
            *(correct, correct, give_back, undo_give_back, give_money_back, move, take_back),
        ),
        Status.CANCELLED: (
            *(correct, give_money_back, keep, move, move, take_back, take_back_what_went_on),
        ),
    }
    #: And on an estimate whose date has passed.
    ONCE_PASSED = (take_from_a_passed_one, take_back, give_a_later_day, book, call_off)
    EVERY = {new, new_and_passed, add_or_lose, *ONCE_PASSED}.union(*USUAL.values())

    def next_step(self):
        if not self.bookings or self.pick.random() < 0.02:
            return Story.new_and_passed, None
        if len(self.bookings) < BOOKINGS or self.pick.random() < 0.02:
            return Story.new, None
        if self.pick.random() < 0.05:
            return Story.add_or_lose, None
        booking = self.till.saved(self.pick.choice(self.bookings))
        status = booking.status if self.pick.random() < 0.85 else self.pick.choice(list(Status))
        steps = self.ONCE_PASSED if self.has_passed(booking) else self.USUAL[status]
        # One that no booking did yet comes sooner, so a short story has every step.
        new = [step for step in steps if step not in self.done]
        return self.pick.choice(new if new and self.pick.random() < 0.4 else steps), booking

    # What must be true after every step

    def assert_the_stock_agrees(self):
        """The pieces of an item are those that a person counted, less what the final bills charged,
        and with what was found again (BILL-10, BILL-13, GODOWN-21)."""
        steps = GoneStep.objects.for_business(self.till.business).filter(undone_at=None)
        owned = self.till.owned(self.counted)
        for (item, counted), there in zip(self.counted.items(), owned, strict=True):
            of_it = steps.filter(gone__line__item=item)
            charged = sum(one.pieces for one in of_it.filter(step=Step.CHARGED))
            found = sum(one.pieces for one in of_it.filter(step=Step.FOUND))
            assert there == counted - charged + found

    def assert_the_money_agrees(self, bookings):
        """Each balance is the sum of its rows, whatever way it is asked for (BILL-17)."""
        for booking in map(self.till.saved, bookings):
            counted = [bill for bill in self.till.bills(booking) if bill.cancelled_at is None]
            assert len(counted) == (booking.status == Status.BILLED)
            rows = self.till.payments(booking)
            paid = sum(one.paid for one in rows if one.corrected_at is None)
            # No more leaves a booking than came to it (BILL-27).
            assert paid >= 0
            assert self.till.paid(booking) == paid
            so_far = self.till.money(booking).so_far
            assert so_far.paid == paid
            if not counted:
                assert self.till.balance(booking) is None
                is_over = booking.status == Status.CANCELLED or self.has_passed(booking)
                waits = paid if is_over else 0
                assert self.till.waits(booking) == waits
                continue
            (bill,) = counted
            amounts = [amount for *_line, amount in self.till.lines(bill)]
            balance = sum(amounts) - bill.discount + bill.round_off - paid
            assert self.till.balance(booking) == balance
            assert so_far.balance == balance
            assert self.till.waits(booking) == max(-balance, 0)
        # What left one booking came to another, and both rows count or neither does (BILL-23).
        moved = [one for booking in self.bookings for one in self.till.payments(booking)]
        moved = [one for one in moved if one.corrected_at is None]
        left, came = (
            sorted((one.send_key, one.amount) for one in moved if one.kind == kind)
            for kind in (Kind.MOVED_OUT, Kind.MOVED_IN)
        )
        assert left == came


# Two that have every kind of step early, because each step is counted by hand.
@pytest.mark.parametrize("seed", [13, 15])
def test_after_any_mix_of_stories_the_stock_the_holds_and_the_balances_equal_their_rows(till, seed):
    story = Story(till, random.Random(seed))  # noqa: S311
    tried = refused = 0
    while tried < STEPS or story.done != Story.EVERY:
        tried += 1
        assert tried < TOO_LONG, {step.__name__ for step in Story.EVERY - story.done}
        step, booking = story.next_step()
        try:
            with transaction.atomic():
                step(story, booking)
            story.done.add(step)
        except ValidationError:
            refused += 1
        except IndexError:
            # Nothing there to act on.
            continue
        till.assert_everything_agrees()
        story.assert_the_stock_agrees()
        # Of the one it was about: a look at all of them takes long, and comes at the end.
        story.assert_the_money_agrees([booking] if booking else [])

    story.assert_the_money_agrees(story.bookings)
    listed = {one.booking.pk: one.amount for one in money_to_give_back(*till.place, NOW)}
    waits = {booking.pk: till.waits(booking) for booking in story.bookings}
    assert listed == {key: amount for key, amount in waits.items() if amount}
    # Now and then it was the wrong time for a step.
    assert refused > 5
