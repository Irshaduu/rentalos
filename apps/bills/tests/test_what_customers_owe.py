"""What a customer still owes over all their bookings, on their page and on the list
(docs/rules/bookings.md, CUST-6). The pages are in `bookings`, which may not know about bills.

It is Saturday 12 December 2026, 10 in the morning.
"""

import re
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bills.tests.conftest import cash
from apps.bookings.selectors import bookings_of_customer, owed_by_customers
from apps.bookings.tests.conftest import NOW
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


def words(html):
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


@pytest.fixture
def pearl(till):
    """A customer with two balances, 700 and 1,000. The others of theirs owe nothing: one is paid,
    one was paid too much, one has no bill yet and one is cancelled."""
    customer = CustomerFactory(business=till.business, name="Pearl")
    dish = till.item(1000, rent=250)
    for amount in (300, 0, 1000, 1200):
        booking = till.back({dish: 4}, customer=customer)
        if amount:
            till.pay(booking, cash(amount))
        till.bill(booking)
    till.back({dish: 4}, customer=customer)
    called_off = till.booked({dish: 4}, customer=customer)
    till.pay(called_off, cash(50))
    till.cancel(called_off)
    return customer


def test_cust_6_what_a_customer_owes_is_every_balance_of_theirs(till, pearl):
    other = CustomerFactory(business=till.business, name="Lotus")

    owed = owed_by_customers(*till.place)

    assert owed[pearl.pk] == 1700
    assert not owed.get(other.pk)
    # The page of the customer adds up the balances that its own rows know.
    months = bookings_of_customer(*till.place, pearl, now=NOW, with_money=True)
    assert sum(row.status.to_pay or 0 for month in months for row in month.rows) == 1700
    assert not owed_by_customers(till.business, BranchFactory(business=till.business))


@pytest.mark.parametrize("role", [Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF])
def test_cust_6_both_pages_say_it_to_a_role_that_sees_money(client, till, pearl, role):
    CustomerFactory(business=till.business, name="Lotus", place="")
    client.force_login(MembershipFactory(branch=till.branch, role=role).user)

    page = words(client.get(reverse("bookings:customer", args=[pearl.pk])).text)
    listed = words(client.get(reverse("bookings:customers")).text)

    assert "Balance ₹1,700" in page
    assert "Name Bookings Balance" in listed
    # Once, beside the one who owes.
    assert re.search(r"Pearl .*5 bookings Balance ₹1,700", listed)
    assert listed.count("₹") == 1


def test_cust_6_with_nothing_owed_the_page_says_nothing_about_it(client, till):
    customer = CustomerFactory(business=till.business)
    client.force_login(MembershipFactory(branch=till.branch, role=Role.ACCOUNTANT).user)

    page = words(client.get(reverse("bookings:customer", args=[customer.pk])).text)

    assert "Balance" not in page
