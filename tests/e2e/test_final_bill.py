"""The final bill in a real browser (docs/rules/bills.md): the Accountant types the charges, sees
the total move, makes the bill after its question, takes the rest of the money and cancels a wrong
bill, and the godown finds a charged piece."""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bills.models import Charge
from apps.bills.selectors import saved_charges
from apps.bills.tests.conftest import Till
from apps.bookings.models import Status
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

DAY = timedelta(days=1)
#: The first bill of a business, whatever the financial year is by now (BILL-12).
FIRST_BILL = r"Final bill \d\d-\d\d/0001"


@pytest.fixture
def till(owner):
    return Till(branch=owner.branch)


@pytest.fixture
def dish(till):
    return till.item(100, name="Chafing dish", rent=Decimal("250.00"))


@pytest.fixture
def booking(till, dish):
    """40 dishes for 10,000. 2 did not come back: 6,400."""
    now = timezone.now()
    customer = CustomerFactory(business=till.business, name="Pearl Events")
    booking = till.trip({dish: 40}, now - 3 * DAY, now - DAY, now=now - 4 * DAY, customer=customer)
    till.leaves(booking, now=now - 3 * DAY)
    till.counted(booking, {"Chafing dish": (38, 0)}, now=now)
    return till.saved(booking)


@pytest.fixture
def signed_in_as(page, sign_in, till):
    """The page of the browser, with a person of this role signed in."""

    def signed_in(role):
        sign_in(page.context, MembershipFactory(branch=till.branch, role=role).user)
        return page

    return signed_in


def bill_page(booking):
    return reverse("bills:final_bill", args=[booking.pk])


def booking_page(booking):
    return reverse("bookings:booking", args=[booking.pk])


def total_of(page):
    return page.locator("#bill-answer .bill-total b")


def test_from_the_charges_to_a_balance_of_0(
    signed_in_as, listening, till, booking, dish, send_twice
):
    page = signed_in_as(Role.ACCOUNTANT)
    page.goto(booking_page(booking))
    page.get_by_role("link", name="Final bill").click()
    form = listening(page.locator("#final-bill"))
    expect(total_of(page)).to_have_text("₹16,400")

    # The server adds up while a person types, and leaves the boxes alone.
    form.get_by_label("Transport").fill("1500")
    expect(total_of(page)).to_have_text("₹17,900")
    form.get_by_label("Washing").fill("4,00")
    expect(page.locator("#bill-answer")).to_contain_text("Washing: Type the amount in numbers")
    form.get_by_label("Washing").fill("400")
    form.get_by_label("Discount").press_sequentially("37")
    expect(total_of(page)).to_have_text("₹18,263")
    expect(form.get_by_label("Discount")).to_be_focused()

    # The round-off is picked, each way with the total it gives, and stays picked while it moves.
    form.get_by_text("₹18,260").click()
    expect(total_of(page)).to_have_text("₹18,260")
    form.get_by_label("Discount").fill("48")
    expect(total_of(page)).to_have_text("₹18,250")
    expect(form.get_by_role("radio", name="₹18,250")).to_be_checked()
    form.get_by_text("None", exact=True).click()
    expect(total_of(page)).to_have_text("₹18,252")
    form.get_by_text("₹18,260").click()
    expect(total_of(page)).to_have_text("₹18,260")

    # Making it asks first, in a box over the page.
    form.get_by_role("button", name="Make the final bill").click()
    box = page.get_by_role("dialog", name="Make the final bill")
    expect(box).to_contain_text("Missing and broken₹6,400")
    expect(box).to_contain_text("Discount−₹48")
    expect(box).to_contain_text("Round-off₹8")
    expect(box).to_contain_text("Final bill₹18,260")
    assert till.bills(booking) == []
    box.get_by_role("link", name="Close").click()
    expect(form.get_by_label("Discount")).to_have_value("48")
    form.get_by_role("button", name="Make the final bill").click()
    # The question itself is a send, and send_twice() would hold it.
    expect(box).to_be_visible()
    sent = send_twice(page, box.get_by_role("button", name="Make this bill"))
    expect(page.get_by_role("heading", level=1)).to_have_text(re.compile(f"^{FIRST_BILL}"))
    assert len(sent) == 1
    (bill,) = till.bills(booking)
    assert till.total(bill) == 18260
    assert till.owned([dish]) == [98]

    # The rest in one tap, and the balance is 0.
    page.wait_for_load_state()
    page.get_by_role("link", name="Add payment").click()
    pay = page.get_by_role("dialog", name="Add payment")
    pay.get_by_label("Amount, in rupees").fill("18260.50")
    pay.get_by_role("button", name="Save payment").click()
    expect(pay.get_by_text("The balance is ₹18,260, so it cannot be more.")).to_be_visible()
    pay.get_by_role("button", name="The balance, ₹18,260").click()
    pay.get_by_role("button", name="Save payment").click()
    expect(page.get_by_text("Saved. UPI ₹18,260.")).to_be_visible()
    page.wait_for_load_state()
    page.goto(bill_page(booking))
    expect(page.get_by_role("heading", name="Paid in full")).to_be_visible()
    expect(page.get_by_role("link", name="Add payment")).to_have_count(0)


def test_bill_8_what_moved_meanwhile_comes_back_with_the_new_total(signed_in_as, till, booking):
    page = signed_in_as(Role.ACCOUNTANT)
    page.goto(bill_page(booking))
    page.get_by_role("button", name="Make the final bill").click()
    box = page.get_by_role("dialog", name="Make the final bill")
    expect(box).to_contain_text("Final bill₹16,400")
    till.came_back(booking, "Chafing dish", whole=1, now=timezone.now())

    box.get_by_role("button", name="Make this bill").click()

    expect(box.get_by_text("The total is ₹13,200 now.")).to_be_visible()
    expect(box).to_contain_text("Final bill₹13,200")
    assert till.bills(booking) == []
    box.get_by_role("button", name="Make this bill").click()
    expect(page.get_by_role("heading", level=1)).to_have_text(re.compile(f"^{FIRST_BILL}"))
    assert till.total(till.the_bill(booking)) == 13200


def test_bill_4_the_charges_are_saved_with_no_bill_and_a_half_typed_page_asks_before_it_is_left(
    signed_in_as, till, booking
):
    page = signed_in_as(Role.ACCOUNTANT)
    page.goto(bill_page(booking))
    page.get_by_label("Transport").fill("1,500")
    page.get_by_role("button", name="Save the charges").click()
    expect(page.locator(".amounts__error")).to_contain_text("with no commas")
    expect(page.get_by_label("Transport")).to_be_focused()

    page.get_by_role("link", name="Pearl Events").click()
    expect(page.get_by_role("dialog", name="Not saved yet")).to_be_visible()
    page.get_by_role("button", name="Stay here").click()
    # The red words are about what stood there before.
    page.get_by_label("Transport").fill("1500")
    expect(page.locator(".amounts__error")).to_have_count(0)
    expect(page.get_by_label("Transport")).not_to_have_attribute("aria-invalid", "true")
    page.get_by_role("button", name="Save the charges").click()

    expect(
        page.get_by_text("The charges are saved. The final bill is not made yet.")
    ).to_be_visible()
    assert saved_charges(*till.place, booking) == {Charge.TRANSPORT: 1500}
    assert till.bills(booking) == []


def test_bill_13_and_godown_21_a_found_piece_and_then_a_cancelled_bill(
    signed_in_as, till, booking, dish
):
    till.bill(booking, discount=100, now=timezone.now())
    page = signed_in_as(Role.GODOWN_MANAGER)
    page.goto(booking_page(booking))
    gone = page.get_by_role("region", name="Missing and broken")
    expect(gone).to_contain_text("Charged on the final bill")
    gone.get_by_role("link", name="Found").click()
    box = page.get_by_role("dialog", name="Found")
    box.get_by_role("textbox").fill("3")
    box.get_by_role("button", name="Save").click()
    expect(box.get_by_text("Only 2 charged and not found yet.")).to_be_visible()
    box.get_by_role("textbox").fill("1")
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved: 1 was found, and is in the stock again.")).to_be_visible()
    expect(gone).to_contain_text("1 found after the final bill")
    assert till.owned([dish]) == [99]

    page = signed_in_as(Role.ACCOUNTANT)
    page.goto(bill_page(booking))
    page.get_by_role("link", name="Cancel this bill").click()
    box = page.get_by_role("dialog", name="Cancel this bill")
    box.get_by_text("Missing pieces came back").click()
    box.get_by_role("button", name="Cancel this bill").click()
    expect(page.get_by_text(re.compile(rf"{FIRST_BILL} is cancelled\."))).to_be_visible()
    # The page is the form again, with the discount as it was. The found piece is not on it.
    expect(page.get_by_label("Discount")).to_have_value("100")
    expect(total_of(page)).to_have_text("₹13,100")
    page.set_viewport_size({"width": 320, "height": 700})
    page.get_by_role("link", name="See the cancelled bill").click()
    # Its number is what a person looks for: never cut in two at its hyphen.
    assert page.locator("h1 .nowrap").evaluate("one => one.getClientRects().length") == 1
    expect(page.locator(".paper__cancelled")).to_have_text("Cancelled")
    assert till.saved(booking).status == Status.BACK
    assert till.owned([dish]) == [100]


def test_with_no_script_the_bill_is_added_up_asked_about_and_made(plain_page, till, booking):
    page = plain_page
    page.goto(bill_page(booking))
    page.get_by_label("Transport").fill("1500")
    page.get_by_label("Discount").fill("7")
    page.get_by_label("Discount").press("Enter")
    # Enter only adds up again.
    expect(total_of(page)).to_have_text("₹17,893")
    page.get_by_text("₹17,890").click()
    page.get_by_role("button", name="Make the final bill").click()
    # Close loses nothing that was typed.
    page.get_by_role("button", name="Close").click()
    expect(page.get_by_label("Transport")).to_have_value("1500")
    expect(total_of(page)).to_have_text("₹17,890")
    page.get_by_role("button", name="Make the final bill").click()
    expect(page.get_by_text("A final bill cannot be changed.")).to_be_visible()
    expect(page.locator("#box")).to_contain_text("Final bill₹17,890")
    assert till.bills(booking) == []
    page.get_by_role("button", name="Make this bill").click()

    expect(page.get_by_text(re.compile(rf"{FIRST_BILL} is made\."))).to_be_visible()
    assert till.total(till.the_bill(booking)) == 17890
