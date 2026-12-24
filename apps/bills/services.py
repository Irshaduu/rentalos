"""Changes to the money of a booking: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/bills.md. Every service that writes a payment locks its booking first, so two
of them, or one and a cancel, meet there (BILL-20). A row about money is never changed and never
deleted: a wrong one is marked, and the right one is a new row (ADR-0024).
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

from apps.bills.models import CORRECTION, TAKEN_OFF, Kind, Payment
from apps.bills.selectors import find_payment, payments_of_form
from apps.bookings.models import Status
from apps.bookings.services import lock_booking
from apps.core.text import tidy

#: The first year a payment may be in. A date box takes a typed year 26 as the year 0026.
FIRST_YEAR = 2000


class Part(NamedTuple):
    """What was paid in one way. A payment has one, or one for each way it was paid (BILL-15)."""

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
    _refuse_a_used_key(key)
    return _receive(booking, key, by, parts, paid_on, now), True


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
    _refuse_a_used_key(new_key)

    wrong.corrected_at, wrong.corrected_by = now, by
    wrong.corrected_why, wrong.corrected_note = why, tidy(note)
    wrong.corrected_key = new_key
    wrong.full_clean()
    wrong.save(update_fields=CORRECTION)
    return _receive(booking, new_key, by, parts, paid_on, now), True


def corrected_already(payment):
    said = _("%(who)s corrected this payment already, on %(when)s.")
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


def _receive(booking, key, by, parts, paid_on, now):
    """The one place that writes money received. Its key was looked at before."""
    rows = [
        Payment(
            business=booking.business,
            branch=booking.branch,
            booking=booking,
            kind=Kind.RECEIVED,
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
