"""Accounts in a real browser (docs/rules/bills.md, BILL-21 to BILL-26): the Accountant opens it in
the morning, gives money back, moves some, takes a balance, and comes back to it each time."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bills.tests.conftest import Till, cash
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

DAY = timedelta(days=1)


@pytest.fixture
def now():
    return timezone.now()


@pytest.fixture
def till(owner):
    return Till(branch=owner.branch)


@pytest.fixture
def pearl(till):
    return CustomerFactory(business=till.business, name="Pearl Events")


@pytest.fixture
def cancelled(till, pearl, now):
    """A booking of Pearl's that was paid 5,000 on, and cancelled."""
    leaves = now + 7 * DAY
    dish = till.item(100, rent=Decimal("250.00"))
    booking = till.trip({dish: 40}, leaves, leaves + 2 * DAY, now=now - DAY, customer=pearl)
    till.pay(booking, cash(5000), now=now, day=1)
    till.cancel(booking, now=now)
    return booking


@pytest.fixture
def due(till, pearl, now):
    """Another one of Pearl's, with a final bill of 1,000 and nothing paid."""
    dish = till.item(100, rent=Decimal("250.00"))
    leaves = now - 5 * DAY
    booking = till.trip({dish: 4}, leaves, leaves + DAY, now=leaves - DAY, customer=pearl)
    till.leaves(booking, now=leaves)
    till.counted(booking, now=leaves + DAY)
    till.bill(booking, now=now)
    return booking


@pytest.fixture
def accountants_page(page, sign_in, till, cancelled, due):
    person = MembershipFactory(branch=till.branch, role=Role.ACCOUNTANT)
    sign_in(page.context, person.user)
    page.goto(reverse("bills:accounts"))
    return page


def test_the_accountant_does_the_work_that_waits_and_comes_back_each_time(
    accountants_page, till, cancelled, due, send_twice
):
    page = accountants_page
    waiting = page.get_by_role("region", name="Money to give back")
    balances = page.get_by_role("region", name="Balance due")
    box = page.get_by_role("dialog", name="Money to give back")
    expect(page.get_by_text("₹1,000 to collect, from 1 booking.")).to_be_visible()

    # Some of it goes back in cash, with a double tap on Save. What a choice asks for shows with it.
    waiting.get_by_role("link").click()
    expect(box.get_by_label("How much of it")).to_have_value("5000")
    expect(box.get_by_label("Date")).to_be_hidden()
    box.get_by_text("Give it back").click()
    expect(box.get_by_label("Date")).to_be_visible()
    expect(box.get_by_label("Move it to")).to_be_hidden()
    box.get_by_label("How much of it").fill("1500")
    box.get_by_text("Cash", exact=True).click()
    sent = send_twice(page, box.get_by_role("button", name="Save"))
    expect(page.get_by_text("₹1,500 is given back, Cash. ₹3,500 still waits.")).to_be_visible()
    assert len(sent) == 1
    expect(waiting).to_contain_text("₹3,500")

    # Some is moved to the other booking, which is its only one, so it is picked already.
    page.wait_for_load_state()
    waiting.get_by_role("link").click()
    box.get_by_text("Move it", exact=True).click()
    expect(box.get_by_label("Move it to")).to_be_visible()
    expect(box.get_by_label("Date")).to_be_hidden()
    box.get_by_role("button", name="Save").click()
    said = f"Booking {due.number} takes at most ₹1,000, its balance."
    expect(box.get_by_text(said)).to_be_visible()
    box.get_by_label("How much of it").fill("400")
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text(f"₹400 is moved to booking {due.number}.")).to_be_visible()
    expect(balances).to_contain_text("₹600")

    # The balance is paid: from the bill, and back here.
    page.wait_for_load_state()
    balances.get_by_role("link").click()
    page.wait_for_load_state()
    page.get_by_role("link", name="Add payment").click()
    pay = page.get_by_role("dialog", name="Add payment")
    pay.get_by_role("button", name="The balance, ₹600").click()
    pay.get_by_role("button", name="Save payment").click()
    expect(page.get_by_role("heading", name="Accounts", exact=True)).to_be_visible()
    expect(page.get_by_text("Saved. UPI ₹600.")).to_be_visible()
    expect(balances).to_contain_text("Nothing is due.")

    # The rest is kept, and nothing waits any more.
    page.wait_for_load_state()
    waiting.get_by_role("link").click()
    box.get_by_text("Keep it").click()
    expect(box.get_by_text("It shows as a cancellation charge")).to_be_visible()
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("₹3,100 is kept, as a cancellation charge.")).to_be_visible()
    expect(waiting).to_have_count(0)
    assert (till.paid(cancelled), till.balance(due)) == (0, 0)


def test_bill_24_a_bill_is_made_from_accounts_and_its_payment_leads_back_there(
    accountants_page, till, pearl, now
):
    page = accountants_page
    leaves = now - 4 * DAY
    dish = till.item(100, rent=Decimal("250.00"))
    booking = till.trip({dish: 8}, leaves, leaves + DAY, now=leaves - DAY, customer=pearl)
    till.leaves(booking, now=leaves)
    till.counted(booking, now=leaves + DAY)
    page.reload()

    page.get_by_role("region", name="Final bills to make").get_by_role("link").click()
    page.wait_for_load_state()
    page.get_by_role("button", name="Make the final bill").click()
    question = page.get_by_role("dialog", name="Make the final bill")
    question.get_by_role("button", name="Make this bill").click()
    expect(page.get_by_text("is made.")).to_be_visible()
    page.wait_for_load_state()
    page.get_by_role("link", name="Add payment").click()
    pay = page.get_by_role("dialog", name="Add payment")
    pay.get_by_role("button", name="The balance, ₹2,000").click()
    pay.get_by_role("button", name="Save payment").click()

    expect(page.get_by_role("heading", name="Accounts", exact=True)).to_be_visible()
    expect(page.get_by_text("Saved. UPI ₹2,000.")).to_be_visible()
    assert till.balance(booking) == 0


def test_a_month_is_saved_as_a_file(accountants_page, now):
    page = accountants_page
    page.get_by_role("link", name="All payments").click()
    expect(page.get_by_role("heading", name="All payments")).to_be_visible()
    # The payment of the fixture is dated 1 December 2026, whatever day it is today.
    page.goto(f"{reverse('bills:payments')}?month=2026-12")

    with page.expect_download() as saved:
        page.get_by_role("link", name="Save as a file").click()

    assert saved.value.suggested_filename == "payments-2026-12.csv"
    written = saved.value.path().read_bytes().decode("utf-8-sig")
    assert '"Pearl Events"' in written
    assert '"5000.00"' in written


def test_bill_26_on_the_booking_what_was_kept_is_corrected_and_waits_again(
    page, sign_in, owner, till, cancelled, now
):
    till.keep(cancelled, 5000, now=now)
    sign_in(page.context, owner.user)
    page.goto(reverse("bookings:booking", args=[cancelled.pk]))
    money = page.get_by_role("region", name="Money")
    expect(money).to_contain_text("Left on it₹0")

    money.get_by_role("link", name="Cancellation charge").click()
    box = page.get_by_role("dialog", name="Correct it")
    box.get_by_text("It was decided otherwise").click()
    box.get_by_role("button", name="Correct it").click()

    expect(page.get_by_text("Corrected. It counts no more")).to_be_visible()
    expect(money).to_contain_text("Paid on it₹5,000")
    expect(money.get_by_role("link", name="Give back, keep or move")).to_be_visible()


def test_with_no_script_money_is_given_back_and_accounts_opens_again(
    plain_page, till, cancelled, due
):
    page = plain_page
    page.goto(reverse("bills:accounts"))
    page.get_by_role("region", name="Money to give back").get_by_role("link").click()
    page.get_by_text("Give it back").click()
    page.get_by_role("button", name="Save").click()

    expect(page.get_by_text("₹5,000 is given back, UPI.")).to_be_visible()
    expect(page.get_by_role("heading", name="Accounts", exact=True)).to_be_visible()
    assert till.waits(cancelled) == 0


def test_on_a_small_phone_the_rent_leaves_the_room_to_the_name(accountants_page, till, now):
    """The word Rent stands above its amount there. Beside it, a name like Crescent Event Management
    broke inside a word. How wide a word is depends on the font of the device, so this looks at
    Rent."""
    page = accountants_page
    leaves = now - 4 * DAY
    booking = till.trip({till.item(50): 42}, leaves, leaves + DAY, now=leaves - DAY)
    till.leaves(booking, now=leaves)
    till.counted(booking, now=leaves + DAY)
    page.goto(reverse("bills:accounts"))
    money = page.get_by_role("region", name="Final bills to make").locator(".ledger__money")

    for width, is_above in ((320, True), (375, False)):
        page.set_viewport_size({"width": width, "height": 640})
        word, amount = money.evaluate(
            """(money) => [money.firstChild, money.lastChild].map((one) => {
              const part = document.createRange();
              part.selectNodeContents(one);
              return part.getBoundingClientRect().toJSON();
            })"""
        )
        assert (word["bottom"] <= amount["top"] + 1) == is_above, width


def test_a_bill_of_another_year_never_runs_into_its_rent_on_a_small_phone(
    accountants_page, till, pearl, now
):
    """Both days say their year then, so the words are longer than on any other row."""
    page = accountants_page
    dish = till.item(500, rent=Decimal("250.00"))
    leaves = now - 400 * DAY
    booking = till.trip({dish: 88}, leaves, leaves + DAY, now=leaves - DAY, customer=pearl)
    till.leaves(booking, now=leaves)
    till.counted(booking, now=leaves + DAY)
    page.set_viewport_size({"width": 320, "height": 640})
    page.goto(reverse("bills:accounts"))

    row = page.get_by_role("region", name="Final bills to make").locator(".ledger__row")
    year = str(timezone.localdate(leaves + DAY).year)
    assert row.inner_text().count(year) == 2
    ends = row.locator(".ledger__main *:visible").evaluate_all(
        "parts => Math.max(...parts.map(part => part.getBoundingClientRect().right))"
    )
    assert ends <= row.locator(".ledger__money").bounding_box()["x"]
