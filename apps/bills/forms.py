"""Checks what was typed about a payment."""

from datetime import date

from django import forms
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bills.models import PICK_WHY, TAKEN_OFF, Payment, Way, WhyCorrected
from apps.bills.services import Part, part_of
from apps.core.forms import text_box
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


class PaymentForm(forms.Form):
    """Money received: how much, how and when, with a second part when it was paid in two ways
    (BILL-14, BILL-15).

    `today` is the day it is now, and `opened_on` the day the page called today. A page left open
    past midnight still holds the day before, which nobody chose, so it asks again (BILL-16).
    """

    # The two that must be there are checked in clean(), in the words of this form. A box that the
    # browser asks for would stop the form that corrects a payment while it is hidden.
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

    why = forms.ChoiceField(
        label=gettext_lazy("What was wrong"),
        choices=WhyCorrected.choices,
        widget=forms.RadioSelect,
        error_messages={"required": PICK_WHY, "invalid_choice": PICK_WHY},
    )
    note = forms.CharField(
        label=gettext_lazy("Note, if you want"),
        max_length=Payment._meta.get_field("corrected_note").max_length,
        required=False,
        widget=text_box(),
    )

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


def day_opened(data):
    """The day that the page which sent this called today, or None when it does not say."""
    try:
        return date.fromisoformat(data.get("opened_on", ""))
    except ValueError:
        return None
