"""Changes to the customers: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md, Customers.
"""

from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from apps.businesses.services import save_once
from apps.core.text import tidy
from apps.customers.models import PHONE_TAKEN, Customer
from apps.customers.selectors import who_has_the_phone

#: What edit_customer() may change.
EDITABLE = {"name", "kind", "phone", "place"}


class PhoneTaken(ValidationError):
    """The phone number belongs to another customer (CUST-2). `customer` is who has it, so the
    page can name them and lead there."""

    def __init__(self, customer):
        said = _("%(customer)s has this number already.") % {"customer": customer.name_and_place}
        super().__init__({"phone": said})
        self.customer = customer


@contextmanager
def _says_who_has_the_phone(customer):
    """Two people can type one number at the same moment. The model's check before saving then
    finds nothing, and PostgreSQL refuses the second. Both ways end in the same words."""
    try:
        yield
    except (ValidationError, IntegrityError) as refused:
        if isinstance(refused, IntegrityError) and (
            refused.__cause__.diag.constraint_name != "customers_customer_phone_once"
        ):
            raise
        if holder := who_has_the_phone(customer):
            raise PhoneTaken(holder) from None
        if isinstance(refused, IntegrityError):
            # Its holder gave the number up in the same moment.
            raise ValidationError({"phone": PHONE_TAKEN}) from None
        raise


def add_customer(business, key, *, name, kind, phone="", place=""):
    """Adds a customer under the key its form was opened with (CUST-1).

    Answers with the customer and whether this call saved it: the same form sent twice adds one.
    """
    customer = Customer(
        id=key, business=business, name=tidy(name), kind=kind, phone=phone, place=tidy(place)
    )
    with _says_who_has_the_phone(customer):
        return save_once(customer)


def edit_customer(business, key, *, changes):
    """Changes a customer. `changes` holds only the boxes this person changed, so two people never
    undo each other's work."""
    if unknown := changes.keys() - EDITABLE:
        raise ValueError(f"A customer's {', '.join(sorted(unknown))} cannot be changed here.")
    with transaction.atomic():
        customers = Customer.objects.for_business(business)
        customer = get_object_or_404(customers.select_for_update(no_key=True), pk=key)
        for column, value in changes.items():
            setattr(customer, column, tidy(value) if column in ("name", "place") else value)
        # Its own savepoint, so PostgreSQL can still say who has the number.
        with _says_who_has_the_phone(customer), transaction.atomic():
            customer.full_clean()
            customer.save(update_fields=list(changes))
    return customer
