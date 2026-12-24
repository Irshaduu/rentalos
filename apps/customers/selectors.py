"""Reading the customers: the list with its search, and one customer (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md, Customers.
"""

from dataclasses import dataclass

from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404

from apps.core.searches import asked_words, is_found, nearly_same
from apps.core.text import tidy
from apps.customers.models import Customer

#: How many customers show at once to pick the right one from.
RIGHT_ONES_SHOWN = 6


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
    customers = list(_by_name(business))
    return CustomerList(
        customer_count=len(customers),
        search=tidy(search),
        customers=_found_in(customers, search),
    )


def customers_of(business):
    """Every customer to pick from. One that was typed twice, and put together with the right one,
    is on no list and takes no booking (CUST-8)."""
    return Customer.objects.for_business(business).filter(right_one=None)


def _by_name(business):
    return customers_of(business).order_by(Lower("name"), Lower("place"), "pk")


def _found_in(customers, search):
    """Those with every typed word in their name or place, or with the typed phone number
    (CUST-4)."""
    words = asked_words(search)
    return [one for one in customers if is_found(words, (one.name, one.place), one.phone)]


def customers_to_pick(business, search):
    """The customers that match a search, to pick for an estimate. None until something is
    typed."""
    return _found_in(_by_name(business), search) if tidy(search) else []


@dataclass(frozen=True)
class ToPick:
    """Some customers to pick from."""

    customers: list
    #: How many more match, so the page says to type more of the name.
    more: int
    #: The one that is picked already, and that this search does not show.
    kept: Customer | None


def right_ones(business, customer, *, search="", picked=""):
    """The customers to pick from, when this one was typed twice (CUST-8): those with nearly the
    same name, until something is typed to find another. `picked` is the key of the one picked
    already, which stays there whatever is typed."""
    others = list(_by_name(business).exclude(pk=customer.pk))
    found = _found_in(others, search) if tidy(search) else nearly_same(customer.name, others)
    shown = found[:RIGHT_ONES_SHOWN]
    kept = next((one for one in others if str(one.pk) == picked and one not in shown), None)
    more = sum(one != kept for one in found[RIGHT_ONES_SHOWN:])
    return ToPick(shown, more, kept)


def find_customer(business, key):
    """This business's customer, or not found."""
    return get_object_or_404(customers_of(business), pk=key)


def saved_customer(business, key):
    """The customer this form already added, or None. A page looks before it checks a form that
    comes again, because its phone number would be refused as taken (docs/ARCHITECTURE.md, Saving
    once)."""
    return customers_of(business).filter(pk=key).first()


def who_has_the_phone(customer):
    """The other customer of the business with this one's phone number, or None (CUST-2)."""
    if not customer.phone:
        return None
    others = customers_of(customer.business).exclude(pk=customer.pk)
    return others.filter(phone=customer.phone).first()
