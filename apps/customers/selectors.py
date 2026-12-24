"""Reading the customers: the list with its search, and one customer (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md, Customers.
"""

from dataclasses import dataclass
from itertools import groupby

from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404

from apps.core.phones import is_digits, is_in_phone, without_zero_in_brackets
from apps.core.text import tidy, words_of
from apps.customers.models import Customer


@dataclass(frozen=True)
class CustomerList:
    """The customers as one person asked for them."""

    #: Of the whole list, whatever was searched.
    customer_count: int
    search: str
    customers: list


def customer_list(business, *, search=""):
    """The customers by name, those with the same name by their place, that match a search
    (CUST-4)."""
    customers = list(_customers(business).order_by(Lower("name"), Lower("place"), "pk"))
    words = words_of(without_zero_in_brackets(tidy(search)))
    return CustomerList(
        customer_count=len(customers),
        search=tidy(search),
        customers=[customer for customer in customers if _is_found(customer, words)],
    )


def _customers(business):
    """Every customer to pick from. One that was typed twice, and put together with the right one,
    is on no list and takes no booking (CUST-8)."""
    return Customer.objects.for_business(business).filter(right_one=None)


def _is_found(customer, words):
    """Whether every typed word is in the customer's name or place, in any order. Digits that
    stand together are one phone number, however it was typed, or a part of one (CUST-4)."""
    names = f"{customer.name}\n{customer.place}".casefold()
    return all(
        (digits and is_in_phone("".join(together), customer.phone))
        or all(word in names for word in together)
        for digits, together in ((key, list(group)) for key, group in groupby(words, is_digits))
    )


def find_customer(business, key):
    """This business's customer, or not found."""
    return get_object_or_404(_customers(business), pk=key)


def saved_customer(business, key):
    """The customer this form already added, or None. A page looks before it checks a form that
    comes again, because its phone number would be refused as taken (docs/ARCHITECTURE.md, Saving
    once)."""
    return _customers(business).filter(pk=key).first()


def who_has_the_phone(customer):
    """The other customer of the business with this one's phone number, or None (CUST-2)."""
    if not customer.phone:
        return None
    others = _customers(customer.business).exclude(pk=customer.pk)
    return others.filter(phone=customer.phone).first()
