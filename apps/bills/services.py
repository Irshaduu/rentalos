"""Changes to the money of a booking: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/bills.md. Every service here locks its booking first, so two of them meet
there: two payments (BILL-20), two that make the final bill, a payment and a cancel. A row about
money is never changed and never deleted: a wrong one is marked, and the right one is a new row
(ADR-0024).
"""

from decimal import Decimal
from typing import NamedTuple

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from apps.bills.models import (
    CANCEL,
    CORRECTION,
    TAKEN_OFF,
    TAKES_CHARGES,
    BillCounter,
    ExtraCharge,
    FinalBill,
    FinalBillLine,
    Kind,
    Payment,
    RoundTo,
    financial_year_of,
)
from apps.bills.selectors import (
    balance_on_each,
    can_be_kept,
    draft_of,
    find_bill,
    find_payment,
    find_taken,
    paid_on_each,
    payments_of_form,
    rows_of_the_same_save,
    saved_bill,
    taken_from,
    waits_on,
)
from apps.bookings.models import Status
from apps.bookings.selectors import never_booked
from apps.bookings.services import is_back_again, is_billed, lock_booking
from apps.businesses.services import save_once
from apps.core.money import in_rupees
from apps.core.text import tidy
from apps.godown.services import charge_gone, lock_gone, open_gone_again

# ---------------------------------------------------------------------------
# Payments

#: The first year a payment may be in. A date box takes a typed year 26 as the year 0026.
FIRST_YEAR = 2000


class Part(NamedTuple):
    """What was paid in one way. A payment has one, or one for each way it was paid (BILL-15). Money
    that is kept or moved has no way."""

    way: str
    amount: Decimal
    reference: str = ""


@transaction.atomic
def add_payment(business, branch, booking_key, key, by, *, parts, paid_on, now=None):
    """Saves money received for a booking, under the key its form was opened with: one row for each
    way it was paid, in one save (BILL-14, BILL-15).

    Answers with the rows and whether this call saved them: the same form sent twice saves once
    (BILL-20).
    """
    booking = lock_booking(business, branch, booking_key)
    # Asked after the lock: a second tap waits there, and then finds the first one.
    if saved := payments_of_form(business, branch, booking, key):
        return saved, False
    now = now or timezone.now()
    if booking.status == Status.CANCELLED:
        raise ValidationError(_("It is cancelled, so it takes no payment."))
    _refuse_a_wrong_day(paid_on, now)
    _refuse_above_the_balance(booking, parts)
    _refuse_a_used_key(key)
    return _write(booking, Kind.RECEIVED, key, by, parts, paid_on, now), True


@transaction.atomic
def correct_payment(
    business, branch, key, new_key, by, *, why, note="", parts=(), paid_on=None, now=None
):
    """Marks a wrong payment, with who, when and why, and puts the right one beside it under the key
    its form was opened with (BILL-19). The wrong one stays, and counts in nothing.

    `parts` and `paid_on` are the right payment. For a reason that takes the money off this booking,
    like a cheque that came back, there is none (TAKEN_OFF). A payment on a cancelled booking can be
    corrected too: it says what was received before.

    Answers with the right rows and whether this call corrected it. The same form sent twice
    corrects it once; one that somebody else corrected meanwhile is refused.
    """
    # Every save of a payment meets at its booking, so the payment is read again after that lock.
    booking = lock_booking(business, branch, find_payment(business, branch, key).booking_id)
    wrong = find_payment(business, branch, key)
    if wrong.corrected_key == new_key:
        return payments_of_form(business, branch, booking, new_key), False
    if wrong.corrected_at:
        raise ValidationError(corrected_already(wrong))
    now = now or timezone.now()
    takes_off = why in TAKEN_OFF
    if takes_off == bool(parts):
        raise ValueError(f"{why!r} {'has no' if takes_off else 'needs a'} right payment.")
    if parts:
        _refuse_a_wrong_day(paid_on, now)
        if (_tidied(parts), paid_on) == ([part_of(wrong)], wrong.paid_on):
            raise ValidationError(_("This is what was saved already. Change what was wrong."))
        _refuse_above_the_balance(booking, parts, wrong=wrong)
    _refuse_below_what_was_taken(booking, wrong, parts)
    _refuse_a_used_key(new_key)
    _mark(wrong, new_key, by, why=why, note=note, now=now)
    return _write(booking, Kind.RECEIVED, new_key, by, parts, paid_on, now), True


def _mark(wrong, key, by, *, why, note, now):
    """Marks a row of money as wrong. It stays, and counts in nothing."""
    wrong.corrected_at, wrong.corrected_by = now, by
    wrong.corrected_why, wrong.corrected_note = why, tidy(note)
    wrong.corrected_key = key
    wrong.full_clean()
    wrong.save(update_fields=CORRECTION)


def _refuse_above_the_balance(booking, parts, *, wrong=None, is_moved=False):
    """Once the final bill is made, no payment takes the balance below 0 (BILL-18, BILL-20). Before
    it any amount is taken, because nothing is final yet.

    The right payment in the place of a `wrong` one can always be as much as that one was. So the
    way or the day of a payment can be put right also when there is money to give back. Money that
    is moved in names the booking, because its page is about another one."""
    balance = balance_on_each(booking.business, booking.branch, [booking]).get(booking.pk)
    if balance is None:
        return
    most = max(balance, Decimal(0)) + (wrong.amount if wrong else 0)
    if sum(part.amount for part in parts) <= most:
        return
    if is_moved and not most:
        said = _("Booking %(number)s is paid, so it takes no money.")
        raise ValidationError({"to": said % {"number": booking.number}})
    if is_moved:
        said = _("Booking %(number)s takes at most %(amount)s, its balance.")
        amount = in_rupees(most)
        raise ValidationError({"amount": said % {"number": booking.number, "amount": amount}})
    if not most:
        raise ValidationError(_("It is paid, so it takes no payment."))
    said = _("The balance is %(amount)s, so it cannot be more.")
    if wrong and balance >= 0:
        said = _("Without this payment the balance is %(amount)s, so it cannot be more.")
    elif wrong:
        said = _("More was paid than the final bill already, so it can be at most %(amount)s.")
    raise ValidationError({"amount": said % {"amount": in_rupees(most)}})


def _refuse_below_what_was_taken(booking, wrong, parts=()):
    """Money that was given back, kept or moved out came from what was paid. So nothing that was
    paid or moved in is taken off while less would be left than that (BILL-27)."""
    paid = paid_on_each(booking.business, booking.branch, [booking])[booking.pk]
    if paid - wrong.amount + sum(part.amount for part in parts) >= 0:
        return
    rows = [
        _("%(what)s %(day)s, %(amount)s")
        % {
            "what": one.kind_before_its_day,
            "day": date_format(one.paid_on, "j M"),
            "amount": in_rupees(one.amount),
        }
        for one in taken_from(booking.business, booking.branch, booking)
    ]
    said = _("Some of this money left booking %(number)s already. Correct that first: %(rows)s.")
    if booking.pk in never_booked(booking.business, booking.branch, [booking]):
        said = _(
            "Some of this money left estimate %(number)s already. Correct that first: %(rows)s."
        )
    raise ValidationError(said % {"number": booking.number, "rows": "; ".join(rows)})


def corrected_already(payment):
    said = _("%(who)s corrected this payment already, on %(when)s.")
    if payment.kind != Kind.RECEIVED:
        said = _("%(who)s corrected this already, on %(when)s.")
    when = date_format(timezone.localtime(payment.corrected_at), "DATETIME_FORMAT")
    return said % {"who": payment.corrected_by.shown_name(), "when": when}


def part_of(payment):
    """What a saved row says was paid."""
    return Part(payment.way, payment.amount, payment.reference)


def _tidied(parts):
    return [part._replace(reference=tidy(part.reference)) for part in parts]


def _refuse_a_used_key(key):
    """An address can be typed by hand. Its key is a UUID7, as ours are (ADR-0008), and no form used
    it before: not one that took a payment, and not one that corrected one, also when no right
    payment came of it."""
    used = Q(send_key=key) | Q(corrected_key=key)
    # with corrected: a key is used up also when what it saved was wrong.
    is_used = (
        # not for_business: a key is unique across businesses, and no page ever gives one twice.
        Payment.objects.filter(used).exists()
    )
    if is_used or key.version != 7:
        raise Http404


def _write(booking, kind, key, by, parts, paid_on, now):
    """The one place that writes a row of money. Its key was looked at before."""
    rows = [
        Payment(
            business=booking.business,
            branch=booking.branch,
            booking=booking,
            kind=kind,
            way=part.way,
            amount=part.amount,
            reference=part.reference,
            paid_on=paid_on,
            made_by=by,
            made_at=now,
            send_key=key,
        )
        for part in _tidied(parts)
    ]
    for row in rows:
        row.full_clean()
        row.save()
    return rows


def _refuse_a_wrong_day(day, now):
    """The day is never in the future (BILL-16), nor in a year that nobody meant."""
    if day > timezone.localdate(now):
        raise ValidationError({"paid_on": _("This day is still to come. Check the date.")})
    if day.year < FIRST_YEAR:
        raise ValidationError({"paid_on": _("This day is long past. Check the year.")})


# ---------------------------------------------------------------------------
# Money to give back


@transaction.atomic
def give_money_back(business, branch, booking_key, key, by, *, part, paid_on, now=None):
    """Money that went back to the customer (BILL-21, BILL-22): paid on a cancelled booking, on an
    estimate whose date has passed, or above a final bill. All that waits, or a part; the rest still
    waits.

    Answers with the rows and whether this call saved them, like add_payment(). So do the other two.
    """
    booking = lock_booking(business, branch, booking_key)
    if saved := payments_of_form(business, branch, booking, key):
        return saved, False
    now = now or timezone.now()
    _refuse_a_wrong_day(paid_on, now)
    _refuse_above_what_waits(booking, part.amount, now)
    _refuse_a_used_key(key)
    return _write(booking, Kind.GIVEN_BACK, key, by, [part], paid_on, now), True


@transaction.atomic
def keep_money(business, branch, booking_key, key, by, *, amount, now=None):
    """Money of a cancelled booking that the business keeps, as a cancellation charge (BILL-23). An
    estimate whose date has passed is cancelled first (BILL-22). Money paid above a final bill is
    never kept (BILL-21)."""
    booking = lock_booking(business, branch, booking_key)
    if saved := payments_of_form(business, branch, booking, key):
        return saved, False
    now = now or timezone.now()
    if not can_be_kept(booking):
        raise ValidationError(_("Only money of a cancelled booking can be kept."))
    _refuse_above_what_waits(booking, amount, now)
    _refuse_a_used_key(key)
    parts, today = [Part("", amount)], timezone.localdate(now)
    return _write(booking, Kind.KEPT, key, by, parts, today, now), True


@transaction.atomic
def move_money(business, branch, booking_key, key, by, *, amount, to_key, now=None):
    """Money that goes on to another booking of the same customer: two rows, out of one and into the
    other, in one save (BILL-23). Answers with the row that left."""
    if to_key == booking_key:
        raise ValueError("Money is moved to another booking.")
    # Both by key, so two moves the other way round never wait for each other.
    both = {one: lock_booking(business, branch, one) for one in sorted([booking_key, to_key])}
    booking, to = both[booking_key], both[to_key]
    if saved := payments_of_form(business, branch, booking, key):
        return saved, False
    now = now or timezone.now()
    if to.customer_id != booking.customer_id:
        raise ValidationError({"to": _("Pick a booking of the same customer.")})
    if to.status == Status.CANCELLED:
        said = _("Booking %(number)s is cancelled, so it takes no money.")
        raise ValidationError({"to": said % {"number": to.number}})
    _refuse_above_what_waits(booking, amount, now)
    parts, today = [Part("", amount)], timezone.localdate(now)
    _refuse_above_the_balance(to, parts, is_moved=True)
    _refuse_a_used_key(key)
    left = _write(booking, Kind.MOVED_OUT, key, by, parts, today, now)
    _write(to, Kind.MOVED_IN, key, by, parts, today, now)
    return left, True


def _refuse_above_what_waits(booking, amount, now):
    waits = waits_on(booking.business, booking.branch, booking, now)
    if amount <= waits:
        return
    if not waits:
        raise ValidationError(_("Nothing waits on it any more."))
    said = _("Only %(amount)s waits, so it cannot be more.")
    raise ValidationError({"amount": said % {"amount": in_rupees(waits)}})


@transaction.atomic
def correct_taken(business, branch, key, new_key, by, *, why, note="", now=None):
    """Marks money that was given back, kept or moved as wrong, with who, when and why (BILL-26).
    Both rows of a move are marked together, whichever of them was picked. No right one stands
    beside it: the money is on its booking again. Where it waits there, it is given back, kept or
    moved once more.

    Answers with the marked row, and whether this call did it.
    """
    # A saved row never changes its booking or its key, so this says what to lock, by key.
    found = rows_of_the_same_save(business, branch, find_taken(business, branch, key))
    keys = sorted(one.booking_id for one in found)
    bookings = {one: lock_booking(business, branch, one) for one in keys}
    wrong = find_taken(business, branch, key)
    if wrong.corrected_key == new_key:
        return wrong, False
    if wrong.corrected_at:
        raise ValidationError(corrected_already(wrong))
    now = now or timezone.now()
    rows = rows_of_the_same_save(business, branch, wrong)
    for one in rows:
        if one.kind == Kind.MOVED_IN:
            _refuse_below_what_was_taken(bookings[one.booking_id], one)
    _refuse_a_used_key(new_key)
    for one in rows:
        _mark(one, new_key, by, why=why, note=note, now=now)
    return find_taken(business, branch, key), True


# ---------------------------------------------------------------------------
# The extra charges


@transaction.atomic
def save_charges(business, branch, booking_key, *, charges):
    """Saves the extra charges of a booking, and makes no bill (BILL-4). `charges` is only what this
    person changed, by its kind. Answers with the booking, and whether anything changed."""
    booking = lock_booking(business, branch, booking_key)
    if booking.status not in TAKES_CHARGES:
        said = _("It is %(status)s now, so its charges cannot change.")
        raise ValidationError(said % {"status": booking.get_status_display()})
    return booking, _keep_charges(booking, charges)


def _keep_charges(booking, charges):
    saved = ExtraCharge.objects.for_business(booking.business).for_branch(booking.branch)
    there = {row.charge: row for row in saved.filter(booking=booking)}
    is_changed = False
    for charge, amount in charges.items():
        row = there.get(charge) or ExtraCharge(
            business=booking.business,
            branch=booking.branch,
            booking=booking,
            charge=charge,
            amount=Decimal(0),
        )
        if row.amount == amount:
            continue
        row.amount = amount
        row.full_clean()
        row.save()
        is_changed = True
    return is_changed


# ---------------------------------------------------------------------------
# The final bill


class TotalChanged(ValidationError):
    """Something of the bill moved since the person saw its total, so none was made (BILL-8)."""

    def __init__(self, draft):
        said = _(
            "Something changed meanwhile, so no bill was made. The total is %(total)s now. Look at "
            "it once more."
        )
        super().__init__(said % {"total": in_rupees(draft.sums.total)})


@transaction.atomic
def make_final_bill(
    business,
    branch,
    booking_key,
    key,
    by,
    *,
    seen,
    charges=None,
    discount=Decimal(0),
    round_to=RoundTo.NONE,
    now=None,
):
    """Makes the final bill of a booking that is Back, under the key its page was opened with
    (BILL-7): its number and its own copy of every line (BILL-11, BILL-12). What is still missing or
    broken is charged and leaves the stock (BILL-10), and the booking is Billed.

    `seen` is the mark of the bill that the person saw (Draft.mark). When anything of it moved
    meanwhile, nothing is saved (BILL-8). `charges` is what this person changed of the extra
    charges, by their kind; they are saved with it.

    Answers with the bill, and whether this call made it: the same form sent twice makes one, and
    uses one number.
    """
    booking = lock_booking(business, branch, booking_key)
    if saved := saved_bill(business, branch, booking, key):
        return saved, False
    gone = lock_gone(booking)
    draft = draft_of(
        business,
        branch,
        booking,
        charges=charges,
        discount=discount,
        round_to=round_to,
        gone=gone,
    )
    if draft.in_the_way:
        raise ValidationError(draft.in_the_way)
    if draft.discount_problem:
        raise ValidationError({"discount": draft.discount_problem})
    if seen != draft.mark:
        raise TotalChanged(draft)
    # Before the lock of the counter: the day says in which year its number is.
    now = now or timezone.now()
    bill, _made_now = save_once(
        FinalBill(
            id=key,
            business=business,
            branch=branch,
            booking=booking,
            number=_next_number(business, branch, timezone.localdate(now)),
            customer=booking.customer.name,
            event=booking.event,
            first_day=booking.first_day,
            last_day=booking.last_day,
            venue=str(booking.venue),
            discount=draft.sums.discount,
            round_off=draft.sums.round_off,
            made_by=by,
            made_at=now,
        ),
        parent="booking",
    )
    for line in draft.sums.lines:
        line.bill = bill
    FinalBillLine.objects.for_business(business).for_branch(branch).bulk_create(draft.sums.lines)
    _keep_charges(booking, charges or {})
    charge_gone(booking, gone, bill.pk, by, now=now)
    is_billed(booking, by, now=now)
    return bill, True


def _next_number(business, branch, day):
    """The next number of this branch in the financial year of this day (BILL-12). Its counter is
    locked until the transaction ends, so two bills never take one number, and a save that fails
    uses none."""
    counters = BillCounter.objects.for_business(business).for_branch(branch)
    counter, _made = counters.select_for_update(no_key=True).get_or_create(
        business=business, branch=branch, financial_year=financial_year_of(day)
    )
    counter.last_number += 1
    counter.save(update_fields=["last_number"])
    return counter.number


@transaction.atomic
def cancel_final_bill(business, branch, key, by, *, why, note="", now=None):
    """Cancels a final bill, with a reason from the list (BILL-13). It is kept with its number. The
    booking is Back again, what was charged is open again and back in the count, and its payments
    stay. Answers with the bill, and whether this call did it."""
    booking = lock_booking(business, branch, find_bill(business, branch, key).booking_id)
    # Read again: another tap can have cancelled it while this one waited.
    bill = find_bill(business, branch, key)
    if bill.cancelled_at:
        return bill, False
    now = open_gone_again(booking, by, now=now)
    bill.cancelled_at, bill.cancelled_by = now, by
    bill.cancelled_why, bill.cancelled_note = why, tidy(note)
    bill.full_clean()
    bill.save(update_fields=CANCEL)
    is_back_again(booking, by, now=now)
    return bill, True
