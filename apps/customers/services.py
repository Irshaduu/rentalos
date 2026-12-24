"""Changes to the customers: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md, Customers.
"""

from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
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
        customer = lock_customers(business, [key])[key]
        for column, value in changes.items():
            setattr(customer, column, tidy(value) if column in ("name", "place") else value)
        # Its own savepoint, so PostgreSQL can still say who has the number.
        with _says_who_has_the_phone(customer), transaction.atomic():
            customer.full_clean()
            customer.save(update_fields=list(changes))
    return customer


def lock_customers(business, keys):
    """These customers by their keys, locked until the transaction ends. One that is not this
    business's, or was put together with the right one, is not found.

    Every service that gives a customer a booking or a home locks it here first, so nothing new
    goes to one that is being put together with another at the same moment (CUST-8). They are
    locked in the order of their keys, and before anything else (CONTRIBUTING.md).
    """
    locked = _locked(business, keys)
    if any(customer.right_one_id for customer in locked.values()):
        raise Http404
    return locked


def _locked(business, keys):
    customers = Customer.objects.for_business(business).filter(pk__in=keys).order_by("pk")
    locked = {customer.pk: customer for customer in customers.select_for_update(no_key=True)}
    if len(locked) != len(set(keys)):
        raise Http404
    return locked


def mark_typed_twice(business, key, right_key, by, *, now=None):
    """Marks a customer that was typed twice, and gives its phone number to the right one, when
    that has none (CUST-8). Answers with the two, locked, and whether this call did it.

    Only its row: the service that calls it moves the bookings and the homes in the same
    transaction (apps/bookings/services.py).
    """
    if key == right_key:
        raise ValidationError(_("This is the same customer. Pick the other one."))
    locked = _locked(business, [key, right_key])
    wrong, right = locked[key], locked[right_key]
    if wrong.right_one_id == right.pk:
        return wrong, right, False
    for customer in (wrong, right):
        if customer.right_one_id:
            said = _("%(customer)s was put together with another customer already.")
            raise ValidationError(said % {"customer": customer.name_and_place})
    phone, wrong.phone = wrong.phone, ""
    wrong.right_one, wrong.put_together_by = right, by
    wrong.put_together_at = now or timezone.now()
    # The wrong one first: a number belongs to one customer at a time (CUST-2).
    wrong.save(update_fields=["phone", "right_one", "put_together_by", "put_together_at"])
    if phone and not right.phone:
        right.phone = phone
        right.save(update_fields=["phone"])
    return wrong, right, True
