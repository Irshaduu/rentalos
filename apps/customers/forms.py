"""Checks what was typed about a customer."""

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.forms import ChangeForm, text_box
from apps.core.phones import PhoneFormField
from apps.customers.models import Customer, Kind
from apps.customers.selectors import customers_of

PICK_THE_RIGHT_ONE = _("Pick the right one.")


class CustomerForm(forms.Form):
    """A new customer. Only the name is needed (CUST-1): most who book are event companies, so
    that kind is picked already."""

    name = forms.CharField(
        label=_("Name"),
        max_length=Customer._meta.get_field("name").max_length,
        widget=text_box(),
        error_messages={"required": _("Type the customer's name.")},
    )
    phone = PhoneFormField(label=_("Phone, if you want"), required=False)
    kind = forms.ChoiceField(
        label=_("Who books"),
        choices=Kind.choices,
        initial=Kind.COMPANY,
        widget=forms.RadioSelect,
        error_messages={"required": _("Pick who books.")},
    )
    place = forms.CharField(
        label=_("Place, if you want"),
        max_length=Customer._meta.get_field("place").max_length,
        required=False,
        widget=text_box(),
    )


class EditCustomerForm(ChangeForm, CustomerForm):
    """A saved customer."""

    def __init__(self, *args, customer, **kwargs):
        opened_with = {name: getattr(customer, name) for name in self.base_fields}
        super().__init__(*args, initial=opened_with, **kwargs)


class RightOneForm(forms.Form):
    """The right one of two customers that are the same (CUST-8)."""

    right = forms.ModelChoiceField(
        label=_("The right one"),
        queryset=Customer.objects.none(),
        widget=forms.RadioSelect,
        error_messages={"required": PICK_THE_RIGHT_ONE, "invalid_choice": PICK_THE_RIGHT_ONE},
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["right"].queryset = customers_of(business)
