"""How the made-up bookings of the command `demo` are made (what they are: demo_bookings.py).

Each thing that happened to a booking is a step with its own moment, and the steps of all of them
are done in the order of those moments, through the services that the pages use, each with the `now`
of its moment and by a person whose role may do it. So every rule held when it was done, and a
later number is never older.
"""

import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal
from functools import partial
from operator import itemgetter

from django.utils import timezone

from apps.bills.management.demo_bookings import (
    CORNER,
    CORNERS_BROKEN,
    HOME,
    HOME_OF,
    REST,
    VENUES,
    BillCancelled,
    Billed,
    Call,
    CameBack,
    Cancel,
    Change,
    Charged,
    Corrected,
    Found,
    GaveBack,
    Kept,
    MoneyBack,
    Moved,
    Paid,
    Priced,
    Printed,
    bookings_of,
)
from apps.bills.models import Way
from apps.bills.selectors import (
    bill_that_counts,
    bookings_that_take_money,
    draft_of,
    money_so_far,
    payments_of,
)
from apps.bills.services import (
    Part,
    add_payment,
    cancel_final_bill,
    correct_payment,
    give_money_back,
    keep_money,
    make_final_bill,
    move_money,
    save_charges,
)
from apps.bookings.selectors import borrowed_of, find_booking, waiting_load
from apps.bookings.services import (
    Edit,
    add_venue,
    call_again,
    cancel_booking,
    change_booking,
    keep_sent_day,
    make_estimate,
    make_it_a_booking,
    save_map_link,
)
from apps.customers.models import Customer
from apps.godown.models import GoneKind
from apps.godown.selectors import Counted, gone_of, load_to_count
from apps.godown.services import (
    came_back,
    check_return,
    give_back,
    mark_found,
    mark_out,
    print_sheet,
    set_borrowed_price,
)
from apps.stock.models import Item, Why
from apps.stock.services import change_count
from apps.users.models import Role

#: The clock of a made-up day. What can happen later has its own, in STEPS.
MADE = time(10, 20)
SENT = time(11, 5)
BOOKED = time(16, 40)
#: A load leaves a little after its loading time, with its sheet printed before it, and is counted a
#: while after it is back.
PRINTED_BEFORE = timedelta(minutes=30)
UNTIL_IT_LEFT = timedelta(minutes=15)
UNTIL_COUNTED = timedelta(minutes=40)
LOADING_BEFORE_SETUP = timedelta(hours=2)


def make_bookings(business, branch, by_role, now):
    """The made-up bookings, for a business that has its stock and its customers. `by_role` is a
    person of each role, by the role."""
    work = MadeUpWork(business, branch, by_role, now)
    work.add_venues()
    steps = [step for one in bookings_of(work.today) for step in work.steps_of(one)]
    for moment, do in sorted(steps, key=itemgetter(0)):
        do(now=moment)
    work.break_corner_pieces()


class MadeUpWork:
    """The work of the office, the godown and the Accountant on the made-up bookings."""

    def __init__(self, business, branch, by_role, now):
        self.place = (business, branch)
        self.owner = by_role[Role.OWNER]
        self.accountant = by_role[Role.ACCOUNTANT]
        self.office = by_role[Role.OFFICE_STAFF]
        self.godown = by_role[Role.GODOWN_MANAGER]
        self.today = timezone.localdate(now)
        self.items = {one.name: one for one in Item.objects.for_business(business)}
        self.customers = {one.name: one for one in Customer.objects.for_business(business)}
        self.venues = {None: None}

    def add_venues(self):
        business, _branch = self.place
        for name, town, link in VENUES:
            self.venues[name], _made = add_venue(business, uuid.uuid7(), name=name, town=town)
            if link:
                save_map_link(business, self.venues[name].pk, link)
        name, town = HOME
        self.venues[name], _made = add_venue(
            business, uuid.uuid7(), name=name, town=town, customer=self.customers[HOME_OF]
        )

    def day(self, days):
        return self.today + timedelta(days=days)

    def at(self, days, clock):
        return timezone.make_aware(datetime.combine(self.day(days), clock))

    def steps_of(self, one):
        """What happened to one booking: the moment of each step, and what does it."""
        key = uuid.uuid7()
        yield self.at(one.made, MADE), partial(self.make, one, key)
        if one.sent:
            yield self.at(one.made, SENT), partial(keep_sent_day, *self.place, key)
        if one.booked is not None and one.booked != one.made:
            book = partial(make_it_a_booking, *self.place, key, self.office)
            yield self.at(one.booked, BOOKED), book
        for step in one.then:
            clock, do = STEPS[type(step)]
            yield self.at(step.on, clock), partial(do, self, one, key, step)
        if one.has_left:
            loads = self.at(one.loading_day, one.loads)
            yield loads - PRINTED_BEFORE, partial(self.print, one, key, None)
            yield loads + UNTIL_IT_LEFT, partial(self.leave, key)
        if one.is_counted:
            counted = self.at(one.back_day, one.back) + UNTIL_COUNTED
            yield counted, partial(self.count, one, key)

    def booking(self, key):
        return find_booking(*self.place, key)

    # The office

    def make(self, one, key, *, now):
        loading_at = self.at(one.loading_day, one.loads)
        make_estimate(
            *self.place,
            key,
            self.office,
            customer=self.customers[one.customer],
            pieces={self.items[name].pk: count for name, count in one.pieces.items()},
            borrowed={uuid.uuid7(): boxes_of(borrowed) for borrowed in one.borrowed},
            booked=one.booked == one.made,
            event=one.event,
            first_day=self.day(one.day),
            last_day=self.day(one.last_day),
            venue=self.venues[one.venue],
            loading_at=loading_at,
            setup_at=loading_at + LOADING_BEFORE_SETUP,
            back_at=self.at(one.back_day, one.back),
            now=now,
            **one.details,
        )

    def call(self, one, key, step, *, now):
        call_again(
            *self.place,
            key,
            uuid.uuid7(),
            self.office,
            call_on=self.day(step.on + step.next_in),
            said=step.said,
            now=now,
        )

    def change(self, one, key, step, *, now):
        change_booking(
            *self.place,
            key,
            self.owner,
            changes=step.details,
            pieces={
                self.items[name].pk: Edit(was=one.pieces.get(name, 0), now=count)
                for name, count in step.pieces.items()
            },
            now=now,
        )

    def cancel(self, one, key, step, *, now):
        cancel_booking(*self.place, key, self.office, why=step.why, note=step.note, now=now)

    # The godown

    def print(self, one, key, step, *, now):
        print_sheet(*self.place, key, uuid.uuid7(), self.godown, now=now)

    def leave(self, key, *, now):
        load = waiting_load(*self.place, self.booking(key))
        mark_out(*self.place, key, self.godown, mark=load.mark, now=now)

    def count(self, one, key, *, now):
        load = load_to_count(*self.place, self.booking(key))
        counts = {}
        for part in load.parts:
            missing, broken = one.gone.get(name_of(part), (0, 0))
            sent = part.pieces_out
            counts[part.pk] = Counted(sent=sent, back=sent - missing, broken=broken)
        check_return(
            *self.place, key, uuid.uuid7(), self.godown, counts=counts, after=load.after, now=now
        )

    def mark_came_back(self, one, key, step, *, now):
        row = missing_row(gone_of(*self.place, self.booking(key)).rows, step.name)
        came_back(
            *self.place,
            row.pk,
            uuid.uuid7(),
            self.godown,
            whole=step.whole,
            broken=step.broken,
            now=now,
        )

    def find(self, one, key, step, *, now):
        row = missing_row(gone_of(*self.place, self.booking(key)).charged, step.name)
        mark_found(*self.place, row.pk, uuid.uuid7(), self.godown, pieces=step.pieces, now=now)

    def give_back(self, one, key, step, *, now):
        borrowed = self.borrowed(key, step.name)
        give_back(*self.place, borrowed.pk, uuid.uuid7(), self.godown, pieces=step.pieces, now=now)

    def borrowed(self, key, name):
        return next(one for one in borrowed_of(*self.place, self.booking(key)) if one.name == name)

    # The money

    def price(self, one, key, step, *, now):
        borrowed = self.borrowed(key, step.name)
        price = Decimal(step.price)
        set_borrowed_price(*self.place, borrowed.pk, self.accountant, price=price, now=now)

    def charge(self, one, key, step, *, now):
        """The charges themselves keep no moment: a final bill has its own copy (ADR-0024)."""
        save_charges(*self.place, key, charges=amounts_of(step.charges))

    def pay(self, one, key, step, *, now):
        parts = self.parts_of(key, step.parts, step.reference)
        paid_on = timezone.localdate(now)
        add_payment(
            *self.place,
            key,
            uuid.uuid7(),
            self.accountant,
            parts=parts,
            paid_on=paid_on,
            now=now,
        )

    def correct(self, one, key, step, *, now):
        wrong = payments_of(*self.place, self.booking(key))[-1]
        parts = self.parts_of(key, step.parts, wrong.reference)
        correct_payment(
            *self.place,
            wrong.pk,
            uuid.uuid7(),
            self.accountant,
            why=step.why,
            parts=parts,
            paid_on=wrong.paid_on if parts else None,
            now=now,
        )

    def parts_of(self, key, parts, reference):
        known = {way: Decimal(amount) for way, amount in parts.items() if amount != REST}
        if REST in parts.values():
            to_pay = money_so_far(*self.place, self.booking(key)).to_pay
            known |= {way: to_pay - sum(known.values()) for way in parts if way not in known}
        return [Part(way, known[way], "" if way == Way.CASH else reference) for way in parts]

    def keep(self, one, key, step, *, now):
        amount = Decimal(step.amount)
        keep_money(*self.place, key, uuid.uuid7(), self.accountant, amount=amount, now=now)

    def give_money_back(self, one, key, step, *, now):
        give_money_back(
            *self.place,
            key,
            uuid.uuid7(),
            self.accountant,
            part=Part(step.way, Decimal(step.amount)),
            paid_on=timezone.localdate(now),
            now=now,
        )

    def move(self, one, key, step, *, now):
        others = bookings_that_take_money(*self.place, self.booking(key), now)
        to = next(other.booking for other in others if other.booking.event == step.to)
        move_money(
            *self.place,
            key,
            uuid.uuid7(),
            self.accountant,
            amount=Decimal(step.amount),
            to_key=to.pk,
            now=now,
        )

    def bill(self, one, key, step, *, now):
        """As its page does: with the total that the person saw."""
        typed = {
            "charges": amounts_of(step.charges),
            "discount": Decimal(step.discount),
            "round_to": step.round_to,
        }
        seen = draft_of(*self.place, self.booking(key), **typed).mark
        make_final_bill(
            *self.place, key, uuid.uuid7(), self.accountant, seen=seen, now=now, **typed
        )

    def cancel_bill(self, one, key, step, *, now):
        bill = bill_that_counts(*self.place, self.booking(key))
        cancel_final_bill(
            *self.place, bill.pk, self.accountant, why=step.why, note=step.note, now=now
        )

    # At the end

    def break_corner_pieces(self):
        """Leaves one booking short, as only this can: no service books pieces that are not there.
        It is done now, with everything else as it stands today."""
        change_count(
            *self.place,
            uuid.uuid7(),
            self.godown,
            item=self.items[CORNER],
            pieces=CORNERS_BROKEN,
            why=Why.BROKEN,
            note="The tops cracked",
            warned=True,
        )


#: What can happen to a booking: when on its day, and what does it. In the order of a day. A load is
#: counted before all of them, unless it came back late in the day.
STEPS = {
    Call: (time(12, 10), MadeUpWork.call),
    BillCancelled: (time(12, 20), MadeUpWork.cancel_bill),
    CameBack: (time(12, 40), MadeUpWork.mark_came_back),
    GaveBack: (time(13, 0), MadeUpWork.give_back),
    Priced: (time(15, 10), MadeUpWork.price),
    Billed: (time(15, 30), MadeUpWork.bill),
    Found: (time(16, 10), MadeUpWork.find),
    Charged: (time(17, 0), MadeUpWork.charge),
    Paid: (time(17, 10), MadeUpWork.pay),
    Corrected: (time(17, 20), MadeUpWork.correct),
    Cancel: (time(17, 30), MadeUpWork.cancel),
    Kept: (time(17, 40), MadeUpWork.keep),
    MoneyBack: (time(17, 45), MadeUpWork.give_money_back),
    Moved: (time(17, 50), MadeUpWork.move),
    Printed: (time(18, 0), MadeUpWork.print),
    Change: (time(19, 10), MadeUpWork.change),
}


def boxes_of(borrowed):
    """A borrowed item as its form gives it."""
    return borrowed._asdict() | {
        "rent": Decimal(borrowed.rent),
        "cost": None if borrowed.cost is None else Decimal(borrowed.cost),
    }


def amounts_of(charges):
    return {charge: Decimal(amount) for charge, amount in charges.items()}


def name_of(part):
    """The name of a line's item, or of a borrowed item."""
    return getattr(part, "item", part).name


def missing_row(rows, name):
    return next(one.row for one in rows if (one.name, one.kind) == (name, GoneKind.MISSING))
