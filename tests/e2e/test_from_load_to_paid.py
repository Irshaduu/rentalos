"""One booking from its load to a balance of 0 in real browsers, each step by the person who does it
(docs/MODULES.md, One booking, start to finish): the godown loads it and counts it on a phone, the
office sees what is missing, and the Accountant bills it and takes the money.

What each page does with a wrong tap, a lost answer or a second one: the tests of that page.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bills.tests.conftest import Till
from apps.bookings.models import Status
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

PHONE = {"width": 375, "height": 812}
DAY = timedelta(days=1)


@pytest.fixture
def till(owner):
    return Till(branch=owner.branch)


@pytest.fixture
def booking(till):
    """20 dishes at 180 and 40 trays at 25: a rent of 4,600. It loads tonight, for tomorrow."""
    tonight = timezone.localtime().replace(hour=23, minute=59, second=0, microsecond=0)
    dish = till.item(30, name="Chafing dish", rent=Decimal(180), purchase_price=Decimal(3200))
    tray = till.item(60, name="Tray", rent=Decimal(25), purchase_price=Decimal(400))
    customer = CustomerFactory(business=till.business, name="Pearl Events")
    made = timezone.now() - DAY
    return till.trip({dish: 20, tray: 40}, tonight, tonight + 2 * DAY, now=made, customer=customer)


@pytest.fixture
def page_of(new_context, sign_in, till):
    """The page of a browser of their own, for a person with this role."""

    def open_page(role):
        context = new_context()
        sign_in(context, MembershipFactory(branch=till.branch, role=role).user)
        return context.new_page()

    return open_page


def test_a_booking_goes_out_comes_back_with_one_missing_and_is_paid_to_a_balance_of_0(
    page_of, till, booking, listening
):
    # The godown marks it Out, and counts it when it is back.
    godown = page_of(Role.GODOWN_MANAGER)
    godown.set_viewport_size(PHONE)
    godown.goto(reverse("godown:godown"))
    today = godown.get_by_role("region", name="today")
    today.get_by_role("link", name="Pearl Events").click()
    expect(godown.get_by_role("heading", level=1, name="Pearl Events")).to_be_visible()
    godown.wait_for_load_state()
    godown.get_by_role("link", name="Mark Out").click()
    box = godown.get_by_role("dialog", name="Mark Out")
    box.get_by_role("button", name="Yes, everything loaded").click()
    expect(godown.get_by_text("It is Out, with 60 pieces.")).to_be_visible()
    godown.wait_for_load_state()
    godown.get_by_role("link", name="Start the return check").click()
    expect(godown.get_by_role("heading", name="Return check")).to_be_visible()
    dishes, trays = (
        godown.get_by_role("group", name=name, exact=True) for name in ("Chafing dish", "Tray")
    )
    trays.get_by_role("radio", name="All 40 back", exact=True).check()

    # The signal goes in the middle of the count, and comes back.
    godown.context.set_offline(True)
    dishes.get_by_role("radio", name="Not all, or broken", exact=True).check()
    dishes.get_by_role("textbox", name="Came back, Chafing dish").fill("19")
    dishes.get_by_role("textbox", name="Of those, broken, Chafing dish").fill("0")
    godown.get_by_role("button", name="Save the count").click()
    expect(godown.locator("#not-sent")).to_be_visible()
    assert till.saved(booking).status == Status.OUT
    godown.context.set_offline(False)
    godown.get_by_role("button", name="Save the count").click()
    expect(godown.get_by_text("Counted: 1 missing.")).to_be_visible()

    # The office opens its Missing & Damage bill.
    office = page_of(Role.OFFICE_STAFF)
    office.goto(reverse("bookings:booking", args=[booking.pk]))
    gone = office.get_by_role("region", name="Missing and broken")
    gone.get_by_role("link", name="Send the bill").click()
    paper = office.locator(".paper")
    expect(paper).to_contain_text("Chafing dish")
    expect(paper).to_contain_text("₹3,200")

    # The Accountant bills it, and takes the money in two payments.
    accountant = page_of(Role.ACCOUNTANT)
    accountant.goto(reverse("bookings:booking", args=[booking.pk]))
    accountant.get_by_role("link", name="Final bill").click()
    # The total follows what is typed, once the page listens.
    listening(accountant.locator("#final-bill"))
    accountant.get_by_label("Transport").fill("1200")
    total = accountant.locator("#bill-answer .bill-total b")
    expect(total).to_have_text("₹9,000")
    accountant.get_by_role("button", name="Make the final bill").click()
    box = accountant.get_by_role("dialog", name="Make the final bill")
    box.get_by_role("button", name="Make this bill").click()
    expect(accountant.get_by_role("heading", level=1)).to_have_text(re.compile(r"/0001"))
    pay = accountant.get_by_role("dialog", name="Add payment")
    money = accountant.get_by_role("region", name="Money")

    accountant.wait_for_load_state()
    accountant.get_by_role("link", name="Add payment").click()
    pay.get_by_label("Amount, in rupees").fill("5000")
    pay.get_by_role("button", name="Save payment").click()
    expect(accountant.get_by_text("Saved. UPI ₹5,000.")).to_be_visible()
    expect(money).to_contain_text("Balance₹4,000")
    accountant.wait_for_load_state()
    money.get_by_role("link", name="Add payment").click()
    pay.get_by_role("button", name="The balance, ₹4,000").click()
    pay.get_by_role("button", name="Save payment").click()
    expect(accountant.get_by_text("Saved. UPI ₹4,000.")).to_be_visible()
    expect(money).to_contain_text("Balance₹0")
    expect(money.get_by_role("link", name="Add payment")).to_have_count(0)

    assert till.balance(booking) == 0
    till.assert_everything_agrees(timezone.now())
