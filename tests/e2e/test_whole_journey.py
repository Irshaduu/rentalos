"""One booking from the first call to a balance of 0, in a real browser (docs/MODULES.md, One
booking, start to finish). Each step is done by the person whose step it is, on the device they
have, and after it each page where something changed says the same pieces and the same rupees.

Each step's own rules have their tests elsewhere. This one holds that the parts fit together."""

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect
from test_booking_journey import PHONE
from test_loading_sheet import print_it
from test_papers import SHARE_MENU, ready, ways
from test_sign_in import digits_in, types

from apps.bills.tests.conftest import Till
from apps.bookings.models import Booking, Status
from apps.users.models import Role
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

DAY = timedelta(days=1)
LAPTOP = {"width": 1280, "height": 720}


@pytest.fixture
def go_to(monkeypatch):
    """Moves the site's clock to an hour of a day from today on. It then runs on from there."""
    real = timezone.now
    today = timezone.localdate()

    def move(days, hour):
        there = timezone.make_aware(datetime.combine(today + days * DAY, time(hour)))
        ahead = there - real()
        monkeypatch.setattr(timezone, "now", lambda: real() + ahead)

    move(0, 10)
    return move


@pytest.fixture
def till(go_to, owner):
    BusinessDetailsFactory(business=owner.business)
    return Till(branch=owner.branch)


@pytest.fixture
def page_of(till, new_context, sign_in):
    """A page of a browser of its own, with a person of this role signed in."""

    def open_page(role, size):
        context = new_context()
        sign_in(context, MembershipFactory(branch=till.branch, role=role).user)
        page = context.new_page()
        page.set_viewport_size(size)
        page.add_init_script(SHARE_MENU)
        return page

    return open_page


@pytest.fixture
def owners_laptop(page, owner, mailoutbox):
    """The Owner signs in with the code from their email, and has a laptop."""
    page.set_viewport_size(LAPTOP)
    page.goto(reverse("home:home"))
    types(page, owner.user.email)
    expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
    page.get_by_label("The code").fill(digits_in(mailoutbox[-1]))
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_text("No booked events from today on.")).to_be_visible()
    return page


def squeezed(words):
    """With no spaces: between two cells of a row only some browsers give one."""
    return "".join(words.split())


def test_one_booking_from_the_first_call_to_a_balance_of_0(
    owners_laptop, page_of, till, go_to, listening, watching
):
    dish = till.item(100, name="Chafing dish", rent=Decimal(250), purchase_price=Decimal(3200))
    tray = till.item(200, name="Tray", rent=Decimal(40))
    office = page_of(Role.OFFICE_STAFF, PHONE)
    accountant = page_of(Role.ACCOUNTANT, LAPTOP)
    godown = page_of(Role.GODOWN_MANAGER, PHONE)
    event = timezone.localdate() + 9 * DAY
    on_the_calendar = f"{event.day} {event:%b}, 1 event"

    def everywhere(**says):
        """The Owner opens each of these pages, and it says each of these words."""
        booking = Booking.objects.for_business(till.business).get()
        addresses = {
            "home": f"{reverse('home:home')}?month={event:%Y-%m}",
            "day": f"{reverse('home:day')}?day={event}",
            "event": reverse("home:event", args=[booking.pk]),
            "availability": f"{reverse('home:availability')}?day={event}",
            "booking": reverse("bookings:booking", args=[booking.pk]),
            "bookings": f"{reverse('bookings:bookings')}?show={booking.status}",
            "customer": reverse("bookings:customer", args=[booking.customer_id]),
            "customers": reverse("bookings:customers"),
            "delivery": reverse("godown:delivery_list", args=[booking.pk]),
            "damage": reverse("godown:damage_bill", args=[booking.pk]),
            "stock": reverse("stock:stock"),
            "item": reverse("stock:item", args=[dish.pk]),
            "accounts": reverse("bills:accounts"),
            "payments": reverse("bills:payments"),
            "bill": reverse("bills:final_bill", args=[booking.pk]),
            "overview": f"{reverse('home:overview')}?month={event:%Y-%m}",
        }
        wrong = {}
        for name, words in says.items():
            owners_laptop.goto(addresses[name], wait_until="domcontentloaded")
            said = squeezed(owners_laptop.get_by_role("main").inner_text())
            if missing := [one for one in words if squeezed(one) not in said]:
                wrong[name] = (missing, said)
        assert wrong == {}

    # The first call. The office is on the way, with a phone: a new customer, and their estimate.
    page = office
    until_quiet = watching(page)
    page.goto(reverse("home:home"))
    page.get_by_role("link", name="Bookings").locator("visible=true").click()
    page.get_by_role("link", name="New estimate").click()
    listening(page.locator("#estimate"))
    page.get_by_label("Find a customer").fill("Lotus Events")
    page.get_by_role("button", name="Add a customer").click()
    page.get_by_label("Phone, if you want").fill("9000000031")
    page.get_by_role("button", name="Save customer").click()
    expect(page.locator(".picked")).to_contain_text("Lotus Events")
    page.get_by_role("button", name="Nikah").click()
    page.get_by_label("Event date").fill(f"{event:%Y-%m-%d}")
    page.get_by_label("Venue", exact=True).fill(till.venue.name)
    page.locator("#found-venues").get_by_role("button").filter(has_text=till.venue.name).click()
    for name, pieces in (("Chafing dish", 40), ("Tray", 60)):
        page.get_by_label("Add an item").fill(name)
        page.locator("#found-items").get_by_role("button").filter(has_text=name).click()
        expect(page.get_by_role("textbox", name=f"Pieces of {name}")).to_be_focused()
        page.keyboard.type(str(pieces))
    expect(page.locator("#estimate-total")).to_contain_text("100 pieces")
    until_quiet()
    page.get_by_role("button", name="Save estimate").click()
    expect(page.get_by_text("Saved. It is estimate 1001, not booked yet.")).to_be_visible()

    # It goes to the customer: a phone shares the file, and a laptop saves it.
    page.get_by_role("link", name="Send the estimate").click()
    expect(page.locator(".paper__total")).to_contain_text("12,400.00")
    if ways(page)[0] == "Share":
        ready(page).click()
        page.wait_for_function("() => window.shared.length === 1")
    else:
        with page.expect_download():
            page.get_by_role("link", name="Download").click()
    everywhere(
        booking=["Estimate 1001", "Rent ₹12,400"],
        bookings=["100 pieces Rent ₹12,400 Estimate"],
        customer=["100 pieces Rent ₹12,400 Estimate"],
        availability=["100 owned 100 available", "200 owned 200 available"],
        overview=["Rent booked ₹0"],
    )

    # Two days later the call is due. They think about it, and then they say yes.
    go_to(2, 11)
    page.goto(reverse("bookings:bookings"))
    page.get_by_role("region", name="To call").get_by_role("link", name="Lotus Events").click()
    page.get_by_role("link", name="Call again later").click()
    box = page.get_by_role("dialog", name="Call again later")
    box.get_by_label("What they said, if you want").fill("They ask at home.")
    box.get_by_role("button", name="Save").click()
    expect(box).to_be_hidden()
    go_to(3, 11)
    page.reload()
    page.get_by_role("button", name="Make it a booking").click()
    expect(page.get_by_text("It is booked. Its pieces are held from")).to_be_visible()
    everywhere(
        home=[on_the_calendar, "Lotus Events", "100 pieces"],
        day=["Lotus Events", "Booked"],
        event=["Booking 1001", "100 in 2 items"],
        booking=["Booking 1001", "Rent ₹12,400"],
        bookings=["100 pieces Rent ₹12,400 Booked"],
        customer=["100 pieces Rent ₹12,400 Booked"],
        availability=["100 owned 40 booked 60 available", "200 owned 60 booked 140 available"],
        overview=["Rent booked ₹12,400", "Chafing dish 1 event ₹10,000", "Tray 1 event ₹2,400"],
    )

    # The Accountant takes an advance.
    page = accountant
    page.goto(reverse("bookings:bookings"))
    page.get_by_role("link", name="Lotus Events").click()
    page.get_by_role("link", name="Add payment").click()
    box = page.get_by_role("dialog", name="Add payment")
    box.get_by_label("Amount, in rupees").fill("5000")
    box.get_by_role("button", name="Save payment").click()
    expect(page.get_by_text("Saved. UPI ₹5,000.")).to_be_visible()
    advance_on = timezone.localdate()
    everywhere(
        booking=["Rent ₹12,400", "−₹5,000 To pay so far ₹7,400"],
        accounts=["Nothing to collect.", "UPI ₹5,000"],
        payments=["₹5,000 received in"],
    )

    # The day before the event. In the godown the sheet is printed, and the load leaves.
    go_to(8, 13)
    page = godown
    page.goto(reverse("godown:godown"))
    today = page.get_by_role("region", name="today")
    expect(today).to_contain_text("100")
    today.get_by_role("link", name="Lotus Events").click()
    page.get_by_role("link", name="Loading Sheet").click()
    print_it(page)
    page.get_by_role("link", name="Mark Out").click()
    box = page.get_by_role("dialog", name="Mark Out")
    expect(box.get_by_text("Did all 100 pieces in 2 items load?")).to_be_visible()
    box.get_by_role("button", name="Yes, everything loaded").click()
    expect(page.get_by_text("It is Out, with 100 pieces.")).to_be_visible()
    everywhere(
        home=[on_the_calendar, "100 pieces"],
        day=["Lotus Events", "Out"],
        event=["100 in 2 items"],
        delivery=["Chafing dish 40", "Tray 60", "Pieces in all 100"],
        bookings=["100 pieces Rent ₹12,400 Out"],
        availability=["100 owned 40 out 60 available", "200 owned 60 out 140 available"],
        item=["Available 60 Out at events 40 Owned 100"],
    )

    # The day after it everything is counted, and 3 dishes are not there.
    go_to(10, 12)
    page.goto(reverse("godown:godown"))
    today.get_by_role("link", name="Lotus Events").click()
    page.get_by_role("link", name="Start the return check").click()
    trays = page.get_by_role("group", name="Tray", exact=True)
    trays.get_by_role("radio", name="All 60 back", exact=True).check()
    dishes = page.get_by_role("group", name="Chafing dish", exact=True)
    dishes.get_by_role("radio", name="Not all, or broken", exact=True).check()
    dishes.get_by_role("textbox", name="Came back, Chafing dish").fill("37")
    dishes.get_by_role("textbox", name="Of those, broken, Chafing dish").fill("0")
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Counted: 3 missing.")).to_be_visible()
    everywhere(
        home=[f"{on_the_calendar}, a final bill is still to make"],
        day=["Lotus Events", "Bill to make"],
        booking=["3 Chafing dish Did not come back. ₹9,600", "To pay so far ₹7,400"],
        bookings=["100 pieces Rent ₹12,400 Bill to make"],
        availability=["3 missing 100 owned 97 available", "200 owned 200 available"],
        item=["Available 97 Missing or broken 3 Owned 100"],
        accounts=["Rent ₹12,400"],
        overview=["Lotus Events Booking 1001", "Bill to make"],
    )

    # The office, at its desk now, sends what is missing with its price.
    page = office
    page.set_viewport_size(LAPTOP)
    page.goto(reverse("bookings:bookings"))
    page.get_by_role("link", name="Lotus Events").click()
    gone = page.get_by_role("region", name="Missing and broken")
    gone.get_by_role("link", name="Send the bill").click()
    expect(page.get_by_role("heading", name="Missing & Damage bill")).to_be_visible()
    expect(page.locator(".paper__total")).to_contain_text("9,600.00")

    # The customer brings 2 of them back.
    go_to(11, 10)
    page = godown
    page.reload()
    gone = page.get_by_role("region", name="Missing and broken")
    gone.get_by_role("link", name="Came back").click()
    box = page.get_by_role("dialog", name="Came back")
    box.get_by_role("group", name="Came back whole").get_by_role("textbox").fill("2")
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved: 2 came back whole")).to_be_visible()
    everywhere(
        booking=["1 Chafing dish Did not come back. ₹3,200"],
        damage=["Did not come back 1 3,200.00 3,200.00", "Total, ₹ 3,200.00"],
        availability=["1 missing 100 owned 99 available"],
        item=["Available 99 Missing or broken 1 Owned 100"],
    )

    # The final bill: 12,400 and 1,975 and 3,200, less 502, and down to the nearest 10.
    go_to(12, 10)
    page = accountant
    page.goto(reverse("bills:accounts"))
    bills = page.get_by_role("region", name="Final bills to make")
    bills.get_by_role("link", name="Lotus Events").click()
    form = listening(page.locator("#final-bill"))
    form.get_by_label("Transport").fill("1500")
    form.get_by_label("Washing").fill("475")
    form.get_by_label("Discount").fill("502")
    total = page.locator("#bill-answer .bill-total b")
    expect(total).to_have_text("₹17,073")
    form.get_by_text("₹17,070").click()
    expect(total).to_have_text("₹17,070")
    form.get_by_role("button", name="Make the final bill").click()
    box = page.get_by_role("dialog", name="Make the final bill")
    expect(box).to_contain_text("Balance₹12,070")
    box.get_by_role("button", name="Make this bill").click()
    expect(page.get_by_text("is made.")).to_be_visible()
    everywhere(
        home=[f"{on_the_calendar}, a balance is due"],
        day=["Balance due ₹12,070"],
        booking=[
            "₹12,070 is still to pay.",
            "Rent ₹12,400 Extra charges ₹1,975 Missing and broken ₹3,200 Discount −₹502",
            "Round-off −₹3 Final bill",
            "Balance ₹12,070",
        ],
        bill=[
            "Balance ₹12,070 Final bill ₹17,070",
            # And on its paper, with the paise.
            "Chafing dish, missing 1 3,200.00 3,200.00",
            "Rent 12,400.00 Extra charges 1,975.00 Missing and broken 3,200.00",
            "Discount −502.00 Round-off −3.00 Final bill, ₹ 17,070.00",
            "Balance, ₹ 12,070.00",
        ],
        bookings=["100 pieces Rent ₹12,400 Balance due"],
        customer=["Balance ₹12,070"],
        customers=["Balance ₹12,070"],
        availability=["Chafing dish 99 owned 99 available"],
        stock=["99 pieces", "200 pieces"],
        item=["Available 99 Owned 99", "−1 Charged on a final bill"],
        accounts=["₹12,070 to collect", "Bill ₹17,070 Paid ₹5,000 Balance ₹12,070"],
        overview=["To collect ₹12,070"],
    )

    # They pay the rest, part of it in cash.
    go_to(14, 10)
    page.goto(reverse("bills:accounts"))
    page.get_by_role("region", name="Balance due").get_by_role("link", name="Lotus Events").click()
    page.get_by_role("link", name="Add payment").click()
    box = page.get_by_role("dialog", name="Add payment")
    box.get_by_label("Amount, in rupees").fill("2070")
    box.get_by_text("Cash", exact=True).first.click()
    box.get_by_text("Part paid another way").click()
    more = box.locator(".second-way")
    more.get_by_label("Amount paid another way").fill("10000")
    more.get_by_text("Bank transfer", exact=True).click()
    box.get_by_role("button", name="Save payment").click()
    expect(page.get_by_text("Saved. Cash ₹2,070 and Bank transfer ₹10,000.")).to_be_visible()
    # Each payment stands in the month of its own day, and the event can be in either one.
    paid = {advance_on: 5000, timezone.localdate(): 12070}

    def received_in(day):
        same_month = [a for d, a in paid.items() if (d.year, d.month) == (day.year, day.month)]
        return f"{sum(same_month):,}"

    everywhere(
        home=[on_the_calendar],
        day=["Lotus Events", "Paid"],
        booking=["Everything is paid.", "Balance ₹0"],
        bill=["Paid in full", "Balance, ₹ 0.00"],
        bookings=["100 pieces Rent ₹12,400 Paid"],
        customer=["100 pieces Rent ₹12,400 Paid"],
        accounts=["Nothing to collect.", "Nothing is due.", "Cash ₹2,070, Bank transfer ₹10,000"],
        payments=[f"₹{received_in(timezone.localdate())} received in"],
        overview=["Rent booked ₹12,400", f"Received ₹{received_in(event)}", "To collect ₹0"],
    )

    # And so say the records themselves.
    booking = Booking.objects.for_business(till.business).get()
    assert booking.status == Status.BILLED
    assert till.balance(booking) == 0
    assert till.owned([dish, tray]) == [99, 200]
    till.assert_everything_agrees(timezone.now())
