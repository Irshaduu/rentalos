"""The money of a booking in a real browser (docs/rules/bills.md): the Accountant takes a payment in
one way and in two, corrects a wrong one, and the office is told about it when it cancels."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bills.models import Way
from apps.bills.services import Part
from apps.bills.tests.conftest import Desk
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

DAY = timedelta(days=1)


@pytest.fixture
def desk(owner):
    return Desk(branch=owner.branch)


@pytest.fixture
def booking(desk):
    """A booking in a week, with a rent of 10,000."""
    now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)
    dish = desk.item(100, name="Chafing dish", rent=Decimal("250.00"))
    customer = CustomerFactory(business=desk.business, name="Pearl Events")
    leaves = now + 7 * DAY
    return desk.trip({dish: 40}, leaves, leaves + 2 * DAY, now=now - DAY, customer=customer)


@pytest.fixture
def accountants_page(page, sign_in, desk, booking):
    """The booking's page, with the Accountant signed in."""
    person = MembershipFactory(branch=desk.branch, role=Role.ACCOUNTANT)
    sign_in(page.context, person.user)
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    return page


def rows_of(desk, booking):
    return [(row.way, row.amount, bool(row.corrected_at)) for row in desk.payments(booking)]


def test_a_payment_in_one_way_and_in_two_and_a_wrong_one_corrected(
    accountants_page, desk, booking, send_twice
):
    page = accountants_page
    money = page.get_by_role("region", name="Money")
    box = page.get_by_role("dialog", name="Add payment")

    # In two ways at once, with a double tap on Save.
    money.get_by_role("link", name="Add payment").click()
    box.get_by_label("Amount, in rupees").fill("2000")
    box.get_by_text("Cash", exact=True).first.click()
    box.get_by_text("Part paid another way").click()
    more = box.locator(".second-way")
    more.get_by_label("Amount paid another way").fill("3000")
    more.get_by_text("UPI", exact=True).click()
    sent = send_twice(page, box.get_by_role("button", name="Save payment"))
    expect(page.get_by_text("Saved. Cash ₹2,000 and UPI ₹3,000.")).to_be_visible()
    assert len(sent) == 1
    assert rows_of(desk, booking) == [(Way.CASH, 2000, False), (Way.UPI, 3000, False)]
    expect(money).to_contain_text("To pay so far₹5,000")

    # The rest, with one tap for the amount.
    page.wait_for_load_state()
    money.get_by_role("link", name="Add payment").click()
    box.get_by_role("button", name="The rest, ₹5,000").click()
    expect(box.get_by_label("Amount, in rupees")).to_have_value("5000")
    box.get_by_text("Cheque", exact=True).first.click()
    box.get_by_label("Reference, if you want").fill("000123")
    box.get_by_role("button", name="Save payment").click()
    expect(page.get_by_text("Saved. Cheque ₹5,000.")).to_be_visible()
    expect(money).to_contain_text("To pay so far₹0")

    # The cheque comes back: no right payment is asked for.
    page.wait_for_load_state()
    money.get_by_role("link", name="Cheque").click()
    box = page.get_by_role("dialog", name="Correct a payment")
    amount = box.get_by_label("Amount, in rupees")
    expect(amount).to_be_visible()
    amount.fill("")
    box.get_by_text("The cheque came back").click()
    expect(amount).to_be_hidden()
    expect(box.get_by_text("nothing takes its place")).to_be_visible()
    box.get_by_role("button", name="Correct this payment").click()
    expect(page.get_by_text("Corrected. It counts no more")).to_be_visible()
    expect(money).to_contain_text("To pay so far₹5,000")

    # The cash was 2,500, not 2,000.
    page.wait_for_load_state()
    money.get_by_role("link", name="Cash").click()
    box.get_by_text("The amount was wrong").click()
    amount.fill("2500")
    box.get_by_role("button", name="Correct this payment").click()
    expect(page.get_by_text("Corrected. Cash ₹2,500 counts now.")).to_be_visible()
    expect(money).to_contain_text("To pay so far₹4,500")
    page.wait_for_load_state()
    money.get_by_text("Show who typed them, 2 corrected").click()
    expect(money.get_by_text("The cheque came back.")).to_be_visible()
    assert desk.paid(booking) == 5500


def test_a_payment_that_did_not_go_stays_as_it_was_typed(accountants_page, desk, booking):
    page = accountants_page
    page.get_by_role("link", name="Add payment").click()
    box = page.get_by_role("dialog", name="Add payment")
    box.get_by_label("Amount, in rupees").fill("1250.50")
    box.get_by_text("Bank transfer", exact=True).first.click()
    page.context.set_offline(True)
    save = box.get_by_role("button", name="Save payment")
    save.click()
    expect(box.locator("#not-sent")).to_be_visible()
    page.context.set_offline(False)

    # A comma comes back beside its box, with the way still picked.
    box.get_by_label("Amount, in rupees").fill("1,250")
    save.click()
    expect(box.get_by_text("with no commas")).to_be_visible()
    expect(box.get_by_label("Amount, in rupees")).to_be_focused()
    expect(box.get_by_role("radio", name="Bank transfer").first).to_be_checked()
    box.get_by_label("Amount, in rupees").fill("1250.50")
    save.click()

    expect(page.get_by_text("Saved. Bank transfer ₹1,250.50.")).to_be_visible()
    assert rows_of(desk, booking) == [(Way.BANK_TRANSFER, Decimal("1250.50"), False)]


def test_bill_16_on_a_box_left_open_past_midnight_the_new_day_can_be_picked(
    accountants_page, desk, booking
):
    page = accountants_page
    today = timezone.localdate()
    page.get_by_role("link", name="Add payment").click()
    box = page.get_by_role("dialog", name="Add payment")
    box.get_by_label("Amount, in rupees").fill("2000")
    # As the box is when it was opened yesterday.
    box.locator("form").evaluate(
        """(form, day) => {
            form.elements.opened_on.value = day;
            form.elements.paid_on.value = form.elements.paid_on.max = day;
        }""",
        f"{today - DAY:%Y-%m-%d}",
    )

    box.get_by_label("Date").fill(f"{today:%Y-%m-%d}")
    box.get_by_role("button", name="Save payment").click()

    expect(page.get_by_text("Saved. UPI ₹2,000.")).to_be_visible()
    assert [row.paid_on for row in desk.payments(booking)] == [today]


def test_book_21_the_office_cancels_and_is_told_what_was_paid(page, sign_in, desk, booking):
    desk.pay(booking, Part(Way.CASH, Decimal(2000)), now=None, day=1)
    office = MembershipFactory(branch=desk.branch, role=Role.OFFICE_STAFF)
    sign_in(page.context, office.user)
    page.goto(reverse("bookings:booking", args=[booking.pk]))

    page.get_by_role("link", name="Cancel this booking").click()
    box = page.get_by_role("dialog", name="Cancel this booking")
    expect(box.get_by_text("₹2,000 was paid on it.")).to_be_visible()
    box.get_by_text("The event was called off").click()
    box.get_by_role("button", name="Cancel this booking").click()

    expect(page.get_by_text("₹2,000 was paid on it, and waits in Accounts")).to_be_visible()
    money = page.get_by_role("region", name="Money")
    expect(money).to_contain_text("Paid on it₹2,000")
    expect(money.get_by_role("link")).to_have_count(0)


def test_with_no_script_a_payment_in_two_ways_is_taken_and_corrected(plain_page, desk, booking):
    page = plain_page
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Add payment").click()
    # Nothing would fill the box.
    expect(page.get_by_role("button", name="The whole rent")).to_be_hidden()
    page.get_by_label("Amount, in rupees").fill("2000")
    page.get_by_text("Part paid another way").click()
    page.get_by_label("Amount paid another way").fill("500")
    page.locator(".second-way").get_by_text("Cash", exact=True).click()
    page.get_by_role("button", name="Save payment").click()
    expect(page.get_by_text("Saved. UPI ₹2,000 and Cash ₹500.")).to_be_visible()

    page.get_by_role("link", name="UPI").click()
    page.get_by_text("It was typed twice").click()
    page.get_by_role("button", name="Correct this payment").click()
    expect(page.get_by_text("Corrected. It counts no more")).to_be_visible()
    assert desk.paid(booking) == 500
