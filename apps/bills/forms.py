"""Checks what was typed about a payment, and about a final bill."""

import uuid
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from django import forms
from django.db import models
from django.template.defaultfilters import floatformat
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bills.models import (
    PICK_WHY,
    PICK_WHY_CANCELLED,
    TAKEN_OFF,
    WHY_WRONG,
    Charge,
    FinalBill,
    Kind,
    Payment,
    RoundTo,
    Way,
    WhyBillCancelled,
)
from apps.bills.services import Part, part_of
from apps.core.forms import ChangeForm, text_box
from apps.core.money import TYPE_AN_AMOUNT, MoneyFormField
from apps.core.text import tidy

PICK_A_WAY = gettext_lazy("Pick how it was paid.")
PICK_A_DATE = gettext_lazy("Pick the date.")


def _way_box(label, **more):
    return forms.ChoiceField(
        label=label,
        choices=Way.choices,
        required=False,
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": PICK_A_WAY},
        **more,
    )


def _reference_box(label):
    return forms.CharField(
        label=label,
        max_length=Payment._meta.get_field("reference").max_length,
        required=False,
        widget=text_box(),
    )


def _why_box(kind):
    """What can have been wrong with money of this kind, to pick from."""
    return forms.ChoiceField(
        label=gettext_lazy("What was wrong"),
        choices=[(why.value, why.label) for why in WHY_WRONG[kind]],
        widget=forms.RadioSelect,
        error_messages={"required": PICK_WHY, "invalid_choice": PICK_WHY},
    )


def _note_box():
    return forms.CharField(
        label=gettext_lazy("Note, if you want"),
        max_length=Payment._meta.get_field("corrected_note").max_length,
        required=False,
        widget=text_box(),
    )


class PaymentForm(forms.Form):
    """Money received: how much, how and when, with a second part when it was paid in two ways
    (BILL-14, BILL-15).

    `today` is the day it is now, and `opened_on` the day the page called today. A page left open
    past midnight still holds the day before, which nobody chose, so it asks again (BILL-16).
    """

    # What must be there is checked in clean(). A box that the browser itself asks for would stop
    # the form that corrects a payment while it is hidden.
    amount = MoneyFormField(label=gettext_lazy("Amount, in rupees"), required=False)
    way = _way_box(gettext_lazy("How"), initial=Way.UPI)
    reference = _reference_box(gettext_lazy("Reference, if you want"))
    # With 0, nothing was paid another way: a second part that was opened can be taken back.
    more_amount = MoneyFormField(
        label=gettext_lazy("Amount paid another way"), required=False, allow_zero=True
    )
    more_way = _way_box(gettext_lazy("How this part was paid"))
    more_reference = _reference_box(gettext_lazy("Reference of this part, if you want"))
    paid_on = forms.DateField(
        label=gettext_lazy("Date"),
        required=False,
        widget=forms.DateInput(attrs={"class": "field__input", "type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": PICK_A_DATE},
    )

    def __init__(self, *args, today, opened_on=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.today, self.opened_on = today, opened_on
        self.fields["paid_on"].initial = today
        self.fields["paid_on"].widget.attrs["max"] = today.isoformat()

    @property
    def is_in_two_ways(self):
        """Whether the second part must be seen when the form comes back."""
        boxes = ("more_amount", "more_way", "more_reference")
        return self.is_bound and any(self.data.get(box) or self.errors.get(box) for box in boxes)

    def clean(self):
        typed = super().clean()
        self._need("amount", TYPE_AN_AMOUNT)
        self._need("way", PICK_A_WAY)
        self._need("paid_on", PICK_A_DATE)
        if self._has_a_second_part():
            self._check_second_part()
        if self._is_an_old_today():
            self._ask_the_date_again()
        return typed

    def _need(self, box, words):
        if box not in self.errors and self.cleaned_data.get(box) in ("", None):
            self.add_error(box, words)

    def _has_a_second_part(self):
        """Whether something was typed or picked for it. A plain 0 takes it back."""
        typed = self.cleaned_data
        if "more_amount" in self.errors or typed.get("more_amount"):
            return True
        return typed.get("more_amount") is None and bool(
            typed.get("more_way") or typed.get("more_reference")
        )

    def _check_second_part(self):
        self._need("more_amount", _("Type how much, or 0 when nothing was paid another way."))
        self._need("more_way", PICK_A_WAY)
        typed = self.cleaned_data
        if typed.get("more_way") and typed["more_way"] == typed.get("way"):
            self.add_error("more_way", _("Both are the same way. Pick another, or type one sum."))

    def _is_an_old_today(self):
        return (
            self.opened_on is not None
            and self.cleaned_data.get("paid_on") == self.opened_on < self.today
        )

    def _ask_the_date_again(self):
        said = _("This page was opened on %(then)s. Today is %(today)s. Check the date, then save.")
        days = {"then": date_format(self.opened_on), "today": date_format(self.today)}
        # The box comes back at today, with everything else as it was typed.
        self.data = self.data.copy()
        self.data["paid_on"] = self.today.isoformat()
        self.add_error("paid_on", said % days)

    def parts(self):
        """What was paid, one Part for each way."""
        typed = self.cleaned_data
        parts = [Part(typed["way"], typed["amount"], tidy(typed["reference"]))]
        if typed.get("more_amount"):
            more = (typed["more_way"], typed["more_amount"], tidy(typed["more_reference"]))
            parts.append(Part(*more))
        return parts

    def is_saved_as(self, payments):
        """Whether these rows are what this form says, so it is the same tap sent twice."""
        return {part_of(payment) for payment in payments} == set(self.parts()) and {
            payment.paid_on for payment in payments
        } == {self.cleaned_data["paid_on"]}


class CorrectForm(PaymentForm):
    """What was wrong with a payment, and the right one (BILL-19). It opens with what was saved, so
    only what was wrong is typed. For a reason that takes the money off this booking there is no
    right one, and the page hides its boxes, so nothing in them counts."""

    #: The reasons with no right payment, for the template.
    taken_off = TAKEN_OFF

    why = _why_box(Kind.RECEIVED)
    note = _note_box()

    field_order = ["why"]

    def __init__(self, *args, payment, today, **kwargs):
        super().__init__(*args, today=today, **kwargs)
        self.initial |= {
            "amount": payment.amount,
            "way": payment.way,
            "reference": payment.reference,
            "paid_on": payment.paid_on,
        }

    @property
    def takes_off(self):
        return self.cleaned_data.get("why") in TAKEN_OFF

    def clean(self):
        if not self.takes_off:
            return super().clean()
        for box in PaymentForm.base_fields:
            self.errors.pop(box, None)
        return self.cleaned_data

    def parts(self):
        return [] if self.takes_off else super().parts()

    def is_saved_as(self, payments):
        if self.takes_off:
            return not payments
        return super().is_saved_as(payments)


class Choice(models.TextChoices):
    """What can happen to money that waits (BILL-21, BILL-22)."""

    GIVE_BACK = "give_back", gettext_lazy("Give it back")
    KEEP = "keep", gettext_lazy("Keep it")
    MOVE = "move", gettext_lazy("Move it")


PICK_A_CHOICE = gettext_lazy("Pick what happens to it.")
PICK_A_BOOKING = gettext_lazy("Pick the booking it goes to.")


#: What each choice writes.
WRITES = {
    Choice.GIVE_BACK: Kind.GIVEN_BACK,
    Choice.KEEP: Kind.KEPT,
    Choice.MOVE: Kind.MOVED_OUT,
}


class WaitingMoneyForm(PaymentForm):
    """What happens to money that waits, all of it or a part. How and when are asked only of money
    that is given back, and to which booking only of money that is moved: the page hides the other
    boxes, so nothing in them counts."""

    more_amount = more_way = more_reference = None
    amount = MoneyFormField(label=gettext_lazy("How much of it"), required=False)
    choice = forms.ChoiceField(
        label=gettext_lazy("What happens to it"),
        widget=forms.RadioSelect,
        error_messages={"required": PICK_A_CHOICE, "invalid_choice": PICK_A_CHOICE},
    )
    to = forms.TypedChoiceField(
        label=gettext_lazy("Move it to"),
        coerce=uuid.UUID,
        empty_value=None,
        required=False,
        widget=forms.Select(attrs={"class": "field__input"}),
        error_messages={"invalid_choice": PICK_A_BOOKING},
    )

    field_order = ["amount", "choice", "to"]

    #: The boxes that only one choice asks for.
    ONLY_FOR = {
        "way": Choice.GIVE_BACK,
        "reference": Choice.GIVE_BACK,
        "paid_on": Choice.GIVE_BACK,
        "to": Choice.MOVE,
    }

    def __init__(self, *args, waits, may_keep, takes, today, **kwargs):
        """`waits` is how much waits, and `takes` the bookings it can be moved to."""
        super().__init__(*args, today=today, **kwargs)
        self.initial["amount"] = waits
        self.fields["choice"].choices = [
            (one.value, one.label) for one in Choice if may_keep or one != Choice.KEEP
        ]
        self.fields["to"].choices = [("", PICK_A_BOOKING)] + [
            (str(one.booking.pk), _in_the_list(one)) for one in takes
        ]
        if len(takes) == 1:
            self.initial["to"] = str(takes[0].booking.pk)

    def clean(self):
        picked = self.cleaned_data.get("choice")
        for box, choice in self.ONLY_FOR.items():
            if picked != choice:
                self.errors.pop(box, None)
        if picked == Choice.GIVE_BACK:
            return super().clean()
        self._need("amount", TYPE_AN_AMOUNT)
        if picked == Choice.MOVE:
            self._need("to", PICK_A_BOOKING)
        return self.cleaned_data

    def is_saved_as(self, payments):
        typed, saved = self.cleaned_data, payments[0]
        if saved.kind != WRITES[typed["choice"]]:
            return False
        if saved.kind == Kind.GIVEN_BACK:
            return super().is_saved_as(payments)
        is_the_same_way = saved.kind == Kind.KEPT or saved.moved_with.pk == typed["to"]
        return is_the_same_way and saved.amount == typed["amount"]


def _in_the_list(takes):
    """A booking to pick, with what is still to pay on its bill."""
    said = _("%(number)s, %(event)s, %(day)s")
    words = {
        "number": takes.booking.number,
        "event": takes.booking.event,
        "day": date_format(takes.booking.first_day, "j M Y"),
    }
    if takes.balance is not None:
        said = _("%(number)s, %(event)s, %(day)s, balance ₹%(balance)s")
        words["balance"] = floatformat(takes.balance, "-2g")
    return said % words


class CorrectTakenForm(forms.Form):
    """What was wrong with money that was given back, kept or moved (BILL-26)."""

    why = _why_box(Kind.GIVEN_BACK)
    note = _note_box()

    def __init__(self, *args, kind, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["why"].choices = [(why.value, why.label) for why in WHY_WRONG[kind]]


def day_opened(data):
    """The day that the page which sent this called today, or None when it does not say."""
    try:
        return date.fromisoformat(data.get("opened_on", ""))
    except ValueError:
        return None


class MovedCharge(NamedTuple):
    charge: str
    saved: Decimal
    typed: Decimal


def _charge_box(charge):
    return MoneyFormField(label=charge.label, required=False, allow_zero=True, zero_is_empty=True)


class BillForm(ChangeForm):
    """What is typed for a final bill: the extra charges (BILL-4), the discount (BILL-5) and the
    round-off, which is picked (BILL-6). An empty amount is none.

    The charges are saved ones, so two people never undo each other's: only what this person changed
    is sent on. The other two are saved with the bill alone. Before the booking is Back there are
    only the charges, and a role that gives no discount has no box for one (ROLE-9).
    """

    # Each is the name of its Charge.
    transport = _charge_box(Charge.TRANSPORT)
    loading = _charge_box(Charge.LOADING)
    washing = _charge_box(Charge.WASHING)
    setup = _charge_box(Charge.SETUP)
    service_staff = _charge_box(Charge.SERVICE_STAFF)
    discount = MoneyFormField(
        label=gettext_lazy("Discount"), required=False, allow_zero=True, zero_is_empty=True
    )
    round_to = forms.ChoiceField(
        label=gettext_lazy("Round-off"),
        choices=RoundTo.choices,
        required=False,
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, charges, before=None, with_discount=True, **kwargs):
        """`charges` is what is saved, by its kind. `before` is the last final bill of this booking,
        which was cancelled: its discount and its way to round are filled in again."""
        super().__init__(*args, **kwargs)
        self.initial = {charge.value: amount for charge, amount in charges.items()}
        if not with_discount:
            del self.fields["discount"], self.fields["round_to"]
            return
        self.initial["discount"] = before.discount if before else Decimal(0)
        self.initial["round_to"] = _way_of(before.round_off if before else 0)
        for box in ("discount", "round_to"):
            self.fields[box].show_hidden_initial = False

    def charge_boxes(self):
        return [self[charge.value] for charge in Charge]

    def clean_round_to(self):
        # The page leaves it out when there is nothing to round.
        return self.cleaned_data["round_to"] or RoundTo.NONE

    def typed(self):
        """What the bill is made with. On a form that was not sent, what it opens with."""
        values = self.cleaned_data if self.is_bound else self.initial
        typed = {box: values[box] for box in ("discount", "round_to") if box in self.fields}
        if self.is_bound:
            typed["charges"] = {
                Charge(box): amount for box, amount in self.changes().items() if box in Charge
            }
        return typed

    def moved_under(self, saved):
        """The charges that somebody else saved while this page was open, and that this person typed
        over. `saved` is what is saved now, by its kind."""
        moved = []
        for charge, typed in self.typed()["charges"].items():
            opened = self.data.get(self.add_initial_prefix(charge.value), "")
            now = saved.get(charge, Decimal(0))
            if now != typed and self.fields[charge.value].has_changed(now, opened):
                moved.append(MovedCharge(charge.label, now, typed))
        return moved

    def as_sent(self):
        """Every box as it was sent, for the box that asks before the bill is made."""
        names = [*self.fields, *(self.add_initial_prefix(box) for box in self.fields)]
        return [(name, self.data[name]) for name in names if name in self.data]


def _way_of(round_off):
    if not round_off:
        return RoundTo.NONE
    return RoundTo.DOWN if round_off < 0 else RoundTo.UP


class CancelBillForm(forms.Form):
    """Why a final bill is cancelled (BILL-13)."""

    why = forms.ChoiceField(
        label=gettext_lazy("Why"),
        choices=WhyBillCancelled.choices,
        widget=forms.RadioSelect,
        error_messages={"required": PICK_WHY_CANCELLED, "invalid_choice": PICK_WHY_CANCELLED},
    )
    note = forms.CharField(
        label=gettext_lazy("Note, if you want"),
        max_length=FinalBill._meta.get_field("cancelled_note").max_length,
        required=False,
        widget=text_box(),
    )
