"""Every page, measured for every role (ADR-0025; docs/DESIGN.md, Accessibility): enough contrast,
every tap 44 pixels, no sideways scroll, no figure or button's words on two lines, no id used
twice, and no script that fails. At five widths, light and dark. The measures: accessibility.js.

It finds the pages by itself, from the permission matrix, with the boxes that open over each one,
so a new page needs no new line. Chrome's engine only: sizes and contrast do not depend on it.
"""

import os
import re
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect
from test_permissions import (
    ACCOUNTANT,
    FILES,
    GODOWN,
    MATRIX,
    OFFICE,
    OWNER,
    SIGNED_OUT,
    address_of,
)
from test_query_counts import FEW, WITH_ROWS

from apps.bills.models import Charge, Kind
from apps.bills.services import save_charges
from apps.bills.tests.conftest import Desk, Till, cash, cheque, upi
from apps.bills.tests.factories import PaymentFactory
from apps.bookings import selectors
from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import Office
from apps.bookings.tests.factories import move_to
from apps.core.tests.photos import photo_file
from apps.customers.tests.factories import CustomerFactory
from apps.godown.services import print_sheet
from apps.godown.tests.conftest import Yard
from apps.stock.models import Why
from apps.stock.services import edit_item
from apps.stock.tests.factories import CountChangeFactory, ItemPhotoFactory, item_with
from apps.users.models import Role
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

pytestmark = pytest.mark.only_browser("chromium")

MEASURES = Path(__file__).with_name("accessibility.js")
#: Where a page loads the measures from. The test answers it, at the site's own address, so the
#: strict rules for scripts (CSP) let it in.
MEASURES_ADDRESS = "/accessibility.js"

#: While you build a page: with ONLY_PAGES=customer, the walk opens only the pages whose name in the
#: matrix holds that word. CI opens them all.
ONLY_PAGES = os.environ.get("ONLY_PAGES", "")

#: The narrowest phone, a usual phone, a tablet, the first width with the sidebar, and a laptop.
WIDTHS = (320, 375, 768, 900, 1280)
PHONE, LAPTOP = 375, 1280

#: A link that opens a box over its page. In a box that is a page of its own, the same link only
#: changes what the box shows, and that is a page of the matrix too.
OPENER = 'body:has(dialog#box) a[hx-get][hx-target="#box"]:visible'
#: A record's key in an address, or a day: every day of the calendar opens one kind of box.
KEY = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|\d{4}-\d{2}-\d{2}")


def set_width(page, width):
    page.set_viewport_size({"width": width, "height": 800})


@pytest.fixture
def measured(page):
    """Measures what the page shows now, at every width, light and dark. Every problem so far is
    in its `problems`."""
    problems = []
    page.route(
        f"**{MEASURES_ADDRESS}",
        lambda route: route.fulfill(path=MEASURES, content_type="text/javascript"),
    )

    def measure(place):
        for look in ("light", "dark"):
            # With no motion, so nothing is measured half-way.
            page.emulate_media(color_scheme=look, reduced_motion="reduce")
            for width in WIDTHS:
                set_width(page, width)
                found = page.evaluate(
                    f"async () => (await import('{MEASURES_ADDRESS}')).findings()"
                )
                problems.extend(f"{place}, {width} {look}: {finding}" for finding in found)

    measure.problems = problems
    return measure


def none_of(problems):
    assert not problems, f"{len(problems)} found:\n" + "\n".join(problems)


def pages_for(visitor, member):
    """The address of each page that this visitor may open. A list has a few rows, made the way
    the query count test makes them, because each row brings links of its own. A picture or a
    paper's file has nothing to measure, and Chrome puts a page of its own around it, whose styles
    our rules refuse (CSP)."""
    business = member.business
    for name in sorted(MATRIX):
        if MATRIX[name][visitor] != 200 or name in FILES or ONLY_PAGES not in name:
            continue
        address = address_of(name, business)
        if name in WITH_ROWS:
            address, add_row = WITH_ROWS[name](member)
            for _ in range(FEW):
                add_row()
        yield address


def boxes_on(page, address):
    """The place of the first link for each kind of box that opens over this page. One box stands
    for its kind. Where the boxes of one kind differ, like the Owner's own and another person's,
    the others get a line in the test of what the walk cannot reach."""
    kinds = {}
    for width in (PHONE, LAPTOP):
        set_width(page, width)
        links = page.locator(OPENER)
        for place, link in enumerate(links.all()):
            kind = KEY.sub("key", link.get_attribute("hx-get"))
            kinds.setdefault(kind, (width, place))
    return kinds


@pytest.mark.parametrize("visitor", [SIGNED_OUT, OWNER, ACCOUNTANT, OFFICE, GODOWN])
def test_every_page_at_every_width_light_and_dark(page, sign_in, measured, visitor):
    if visitor in (SIGNED_OUT, OWNER):
        member = MembershipFactory(owner=True)
    else:
        member = MembershipFactory(role=Role(visitor))
    if visitor != SIGNED_OUT:
        sign_in(page.context, member.user)
    failed = []
    page.on("pageerror", lambda error: failed.append(f"{page.url}: {error}"))
    page.on("console", lambda said: failed.append(said.text) if said.type == "error" else None)

    for address in pages_for(visitor, member):
        answer = page.goto(address)
        assert answer.status == 200, f"{address} answered {answer.status}"
        measured(address)
        for kind, (width, place) in boxes_on(page, address).items():
            set_width(page, width)
            page.goto(address)
            page.locator(OPENER).nth(place).click()
            expect(page.locator("dialog#box")).to_be_visible()
            measured(f"{address} with {kind}")

    none_of(measured.problems + failed)


def test_the_menus_and_the_pages_that_say_no(page, sign_in, measured):
    """Each role's menus, open; then the pages for what cannot be shown (docs/DESIGN.md, Screen
    states). Some of those need a server in trouble or a form that no page has, so the test hands
    them over."""
    business = MembershipFactory(owner=True).business
    for role in Role.values:
        person = MembershipFactory(owner=role == OWNER, business=business, role=role)
        sign_in(page.context, person.user)
        for menu in (".account--phone", ".sidebar .account", ".more"):
            set_width(page, LAPTOP if menu.startswith(".sidebar") else PHONE)
            page.goto("/")
            toggle = page.locator(f"{menu} > summary")
            # More is there only for a role with more than five sections.
            if menu == ".more" and not toggle.count():
                continue
            toggle.click()
            measured(f"{role}, {menu} open")

    refused = next(name for name in sorted(MATRIX) if MATRIX[name][GODOWN] == 403)
    sign_in(page.context, MembershipFactory(business=business).user)
    for address, status in ((address_of(refused, business), 403), ("/no-such-page/", 404)):
        assert page.goto(address).status == status
        measured(address)
    for template in ("400.html", "403_csrf.html", "413.html", "500.html"):
        html = render_to_string(template)
        page.route(f"**/{template}", lambda route, _, html=html: route.fulfill(body=html))
        page.goto(f"/{template}")
        expect(page.get_by_role("link", name="Go to the start page")).to_be_visible()
        measured(template)

    none_of(measured.problems)


def test_what_a_page_shows_only_after_a_form_is_sent(
    page, sign_in, owner, business, measured, listening
):
    """What the walk above cannot reach: no address opens it, or it opens the box of another
    record."""

    def send(button):
        page.get_by_role("button", name=button).click()

    page.goto(reverse("users:sign_in"))
    page.get_by_role("textbox").fill("BCDFGHJK")
    send("Continue")
    expect(page.locator(".field__error")).to_be_visible()
    measured("a code that does not work")
    page.get_by_role("textbox").fill(owner.user.email)
    send("Continue")
    expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
    measured("the 6 digits")
    page.get_by_role("textbox").fill("12")
    send("Sign in")
    expect(page.locator(".field__error")).to_be_visible()
    measured("the 6 digits, refused")
    page.goto(reverse("users:sign_in"))
    page.get_by_role("textbox").fill("somebody-else-with-a-long-name@example.com")
    send("Continue")
    expect(page.get_by_text("You can ask for another after")).to_be_visible()
    measured("an email that has to wait")

    person = MembershipFactory(business=business)
    MembershipFactory(business=business, is_active=False, user__first_name="Suresh")
    sign_in(page.context, owner.user)
    page.goto(reverse("users:users"))
    page.get_by_role("link", name="Suresh").click()
    expect(page.get_by_role("button", name="Turn on")).to_be_visible()
    measured("a person who is turned off")
    page.goto(reverse("users:users"))
    page.get_by_role("link", name="Add a user").click()
    # An Owner with no email.
    page.get_by_label("Name").fill("Meera")
    page.get_by_role("dialog").get_by_text("Owner", exact=True).click()
    send("Add a user")
    expect(page.locator("dialog .field__error").first).to_be_visible()
    measured("a new person, refused")
    page.context.set_offline(True)
    send("Add a user")
    expect(page.locator("#not-sent")).to_be_visible()
    page.context.set_offline(False)
    measured("not sent, in a box")
    page.route("**/users/new/**", lambda route: route.fulfill(status=500))
    send("Add a user")
    expect(page.locator("#not-sent")).to_contain_text("it may be saved already")
    page.unroute("**/users/new/**")
    measured("an error after a send, in a box")

    def open_person():
        page.goto(reverse("users:users"))
        page.get_by_role("link", name=person.user.first_name).click()
        expect(page.get_by_role("button", name="Make a sign-in code")).to_be_visible()

    # The walk opens the first person's box: the Owner's own, with no code, role or Turn off.
    open_person()
    measured("another person's box")
    page.get_by_role("dialog").get_by_role("link", name="Turn off").click()
    expect(page.get_by_role("button", name="Turn off")).to_be_visible()
    measured("Turn off, in a box")
    open_person()
    send("Make a sign-in code")
    expect(page.locator("#code")).to_be_visible()
    measured("a new code")

    item = item_with(20, owner.branch, name="Chafing dish, steel")
    page.goto(reverse("stock:stock"))
    page.get_by_role("link", name="Add item").click()
    box = listening(page.get_by_role("dialog"))
    box.get_by_label("Name").fill(item.name)
    expect(box.get_by_text("Already in the stock:")).to_be_visible()
    box.get_by_role("radio", name=item.category.name).check()
    box.get_by_label("Pieces you own").fill("40")
    box.get_by_label("Rent for one piece").fill("180")
    send("Save item")
    expect(box.locator(".field__error:visible").first).to_be_visible()
    measured("a new item, refused")
    box.get_by_label("Name").fill("Chafing dish, copper, with a stand and two fuel holders")
    send("Save item")
    expect(page.locator(".is-new")).to_be_visible()
    measured("the list at the item just added")
    page.goto(reverse("stock:item", args=[item.pk]))
    page.get_by_role("link", name="Change the count").click()
    box = page.locator("#box")
    box.get_by_text("Take out pieces", exact=True).click()
    box.get_by_role("textbox", name="How many pieces").fill("21")
    expect(box.get_by_text("Only 20 are in the godown now")).to_be_visible()
    send("Take out 21 pieces")
    expect(box.locator(".field__error").first).to_be_visible()
    measured("too many pieces to take out")

    # Photos: beside their button on a new item, refused, big in the item's box, and not sent.
    a_photo = {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": photo_file().read()}
    no_photo = a_photo | {"buffer": b"This is no photo."}
    page.goto(reverse("stock:stock"))
    page.get_by_role("link", name="Add item").click()
    box.get_by_label("Add a photo").set_input_files(a_photo)
    expect(box.get_by_text("Photo added")).to_be_visible()
    measured("a new item with its photo")
    box.get_by_label("Change").set_input_files(no_photo)
    expect(box.get_by_role("alert")).to_be_visible()
    measured("a new item, its photo refused")
    ItemPhotoFactory(business=business, item=item)
    page.goto(reverse("stock:item", args=[item.pk]))
    expect(box.get_by_role("img", name="Photo of Chafing dish, steel")).to_be_visible()
    measured("an item with its photo")
    page.goto(reverse("stock:stock"))
    page.get_by_role("link", name="Chafing dish, steel").click()
    page.context.set_offline(True)
    box.get_by_label("Change the photo").set_input_files(a_photo)
    expect(box.locator("#not-sent")).to_be_visible()
    page.context.set_offline(False)
    measured("a photo that did not go")

    # A long word with no space: nothing may push the page or the box wider than the screen.
    long = {"name": "Internationalweddingsandconventions" * 2, "place": "Conventioncentretown" * 4}
    customer = CustomerFactory(business=business, **long)
    page.goto(reverse("bookings:customer", args=[customer.pk]))
    measured("a customer with a long name")
    # The phone's top bar cuts it: the whole name is the heading right under it.
    set_width(page, WIDTHS[0])
    name = page.locator(".topbar__title")
    assert name.evaluate("line => line.scrollWidth > line.clientWidth")
    assert name.bounding_box()["height"] < 30
    page.goto(reverse("bookings:customers"))
    page.get_by_role("link", name="Add customer").click()
    box = page.get_by_role("dialog")
    box.get_by_label("Name").fill("Grand Weddings")
    box.get_by_label("Phone").fill(customer.phone)
    send("Save customer")
    expect(box.get_by_role("link", name="Open this customer")).to_be_visible()
    measured("a phone number that another customer has")
    page.goto(reverse("bookings:customers"))
    set_width(page, WIDTHS[0])
    # The card cuts what is wider, so no sideways scroll would tell.
    for line in (page.locator(".ledger__name"), page.locator(".ledger__under")):
        assert line.evaluate("line => line.scrollWidth <= line.closest('.ledger').clientWidth")
    page.goto(reverse("bookings:customers") + "?q=" + "nobodywiththisname" * 5)
    expect(page.get_by_role("heading", name="Nothing matched")).to_be_visible()
    measured("a search that finds nobody")

    # Business details with a logo, then refused with a new one.
    BusinessDetailsFactory(business=business, made_by=owner.user, how_to_pay="samplebank" * 25)
    page.goto(reverse("users:business_details"))
    expect(page.get_by_role("img", name="The logo on the papers now")).to_be_visible()
    measured("Business details with a logo")
    page.get_by_label("Phone", exact=True).fill("12")
    page.get_by_label("Logo, if any").set_input_files(a_photo)
    send("Save")
    expect(page.locator(".field__error")).to_have_count(2)
    measured("Business details, refused")

    none_of(measured.problems)


def test_a_booking_in_every_state(page, sign_in, owner, business, measured, monkeypatch):
    """What a booking shows only in some states: what is short, what is late, its hand-overs, its
    changes, and the boxes of an estimate. Then the same bookings on Availability and on the box of
    an item."""
    office = Office(branch=owner.branch)
    dish, tray = office.item(10, name="Chafing dish, steel"), office.item(1500, name="Tray")
    now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)

    def day(days, hours=0):
        return now + timedelta(days=days, hours=hours)

    def trip(pieces, start, end, *, made=0, **more):
        customer = CustomerFactory(business=business)
        return office.trip(
            pieces, day(start), day(end), now=day(made or start, -1), customer=customer, **more
        )

    long = "Conventioncentretown" * 4
    office.out({dish: 5}, day(-5), day(-3), customer=CustomerFactory(business=business))
    trip({dish: 1}, -4, -2)
    first = trip({tray: 1200, dish: 3}, 3, 5, made=-10)
    second = trip({tray: 1100, dish: 1}, 6, 8, made=-10)
    estimate = trip(
        {dish: 9, tray: 1500},
        6,
        8,
        made=-1,
        booked=False,
        event=long,
        note=long * 4,
        for_godown=long * 2,
        contact_name=long,
        contact_phone="+919000000001",
        borrowed={
            uuid.uuid7(): {"name": long, "lender": long, "pieces": 1200, "rent": Decimal(99999)}
        },
    )
    office.change(first, now=day(0), changes={"note": long}, pieces={tray.pk: Edit(1200, 1100)})
    cancelled, _now = office.cancel(trip({tray: 1}, 20, 22, made=-1), note=long, now=timezone.now())
    sign_in(page.context, owner.user)

    def open_page(booking):
        page.goto(reverse("bookings:booking", args=[booking.pk]))

    open_page(estimate)
    expect(page.get_by_text("Not enough, even if everything comes back:")).to_be_visible()
    expect(page.get_by_text("Not back yet from")).to_be_visible()
    expect(page.get_by_text("Not marked Out for")).to_be_visible()
    measured("an estimate that is short, with long names")
    customer = CustomerFactory(business=business, name=long)
    office.change(estimate, now=day(0), changes={"customer": customer})
    page.goto(reverse("bookings:estimate_paper", args=[estimate.pk]))
    with page.expect_download() as saved:
        page.get_by_role("link", name="Download").click()
    assert saved.value.path()
    page.reload()
    expect(page.get_by_text("first sent on")).to_be_visible()
    measured("the paper of an estimate that was sent, with long names")
    open_page(estimate)
    set_width(page, PHONE)
    page.get_by_role("link", name="Call again later").click()
    box = page.get_by_role("dialog")
    box.get_by_label("Or pick a day").fill(f"{day(-1):%Y-%m-%d}")
    # Past its first box, which the browser itself would stop.
    box.locator("form").evaluate("form => (form.noValidate = true)")
    box.get_by_role("button", name="Save").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("a call on a day that has passed")
    for booking in (first, second):
        open_page(booking)
        expect(page.get_by_role("region", name="Hand-overs")).to_be_visible()
    open_page(first)
    page.get_by_text("Show 2 changes").click()
    measured("a booking with a hand-over and its changes")
    set_width(page, PHONE)
    page.get_by_role("link", name="Cancel this booking").click()
    box.locator("form").evaluate("form => (form.noValidate = true)")
    box.get_by_role("button", name="Cancel this booking").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("a cancel with no reason")
    open_page(cancelled)
    measured("a cancelled booking")
    page.goto(reverse("bookings:bookings") + "?show=billed")
    measured("a chip with nothing")
    monkeypatch.setattr(selectors, "PART", 1)
    office.cancel(trip({tray: 1}, 60, 62, made=-1), now=timezone.now())
    page.goto(reverse("bookings:bookings") + "?show=cancelled")
    expect(page.get_by_role("link", name="1 more before")).to_be_visible()
    measured("a list of what is over, with older ones")

    # What the bookings hold, on Availability and on an item's box: short, few left, late.
    CountChangeFactory(branch=owner.branch, item=tray, pieces=-500, why=Why.LOST)
    office.item(12345, name=long)
    availability = reverse("home:availability")
    page.goto(f"{availability}?day={day(4):%Y-%m-%d}")
    expect(page.get_by_text("Bookings hold more than you own on this day:")).to_be_visible()
    measured("Availability with a short day and a long name")
    page.goto(f"{availability}?month={day(40):%Y-%m}")
    expect(page.locator(".calendar").get_by_role("link", name="Today")).to_be_visible()
    measured("Availability with another month")
    page.goto(f"{availability}?q=" + "nothingwiththisname" * 5)
    expect(page.get_by_role("heading", name="Nothing matched")).to_be_visible()
    measured("Availability with nothing found")
    # Due back a minute ago and not counted yet, and the next booking leaves now.
    plate = office.item(15000, name=f"{long}s")
    moment = timezone.now().replace(second=0, microsecond=0)
    minute_ago, tomorrow = moment - timedelta(minutes=1), moment + timedelta(days=1)
    office.out({plate: 12000}, day(-2), minute_ago, customer=customer)
    office.trip({plate: 15000}, moment, tomorrow, now=day(-1), customer=customer)
    page.goto(availability)
    expect(page.get_by_text("Waits for 12,000, due back earlier today")).to_be_visible()
    measured("Availability with pieces that were due back earlier today")
    page.goto(reverse("stock:item", args=[dish.pk]))
    expect(page.get_by_text("Not marked Out")).to_be_visible()
    measured("an item with a late load")
    edit_item(business, plate.pk, owner.user, changes={"name": "Plate"})
    page.goto(reverse("stock:item", args=[plate.pk]))
    expect(page.get_by_text("Waits for 12,000, due back earlier today.")).to_be_visible()
    expect(page.get_by_text(f"{long}s", exact=True)).to_be_visible()
    measured("an item that waits for pieces of today, with a long old name")

    # On Home, a load that should have left yesterday.
    late = trip({tray: 1}, -1, 1, made=-3)
    page.goto(reverse("home:home"))
    expect(page.locator(f"#event-{late.pk}").get_by_text("Not marked Out")).to_be_visible()
    measured("Home with a load that nobody marked Out")
    page.goto(reverse("home:event", args=[late.pk]))
    expect(page.get_by_text("Not marked Out")).to_be_visible()
    measured("the box of a load that nobody marked Out")

    twice = CustomerFactory(business=business, name=long)
    for _ in range(8):
        CustomerFactory(business=business, name=long, place=long)
    page.goto(reverse("bookings:put_together", args=[twice.pk]))
    page.locator("#put-together").evaluate("form => (form.noValidate = true)")
    page.get_by_role("button", name="Put together").click()
    expect(page.locator(".field__error")).to_be_visible()
    page.locator(".choice-card").first.click()
    measured("two customers to put together")

    none_of(measured.problems)


def test_home_in_every_state(page, sign_in, owner, business, measured):
    """What Home and its boxes show only in some states: hand-overs, a late load, what is short,
    long names, another month, a past day with what is still open on it, and each next step."""
    office = Yard(branch=owner.branch)
    long = "Conventioncentretown" * 4
    dish, tray = office.item(10, name="Chafing dish, steel"), office.item(1500, name=long)
    now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)
    fountain = {"name": long, "lender": long, "pieces": 1200, "rent": Decimal(9)}

    def trip(pieces, start, end, **more):
        customer = CustomerFactory(business=business, name=more.pop("name", None) or "Pearl Events")
        starts, ends = now + timedelta(days=start), now + timedelta(days=end)
        made = min(starts, now) - timedelta(days=9)
        return office.trip(pieces, starts, ends, now=made, customer=customer, **more)

    def short(booking):
        """Booked while its pieces were there, and short since."""
        booking.status = "booked"
        booking.save()
        return booking

    left = now - timedelta(days=5)
    office.out({dish: 8}, left, left + timedelta(days=2))
    late = short(trip({dish: 9}, 1, 3, booked=False, borrowed={uuid.uuid7(): fountain}))
    first = trip({tray: 1200}, 4, 6, name=long, event=long, site_manager=long, service_staff=12)
    trip({tray: 1100}, 7, 9)
    lacking = short(trip({dish: 1200}, 10, 12, booked=False))
    trip({tray: 1}, 30, 32)
    sign_in(page.context, owner.user)

    page.goto(reverse("home:home"))
    expect(page.get_by_text("5 days late").or_(page.get_by_text("3 days late"))).to_be_visible()
    expect(page.get_by_text("short, even if everything comes back")).to_be_visible()
    expect(page.get_by_role("link", name="1 more event after")).to_be_visible()
    measured("Home with a late load, a short one, hand-overs and long names")
    for booking in (late, first, lacking):
        for width in (PHONE, LAPTOP):
            set_width(page, width)
            page.goto(reverse("home:home"))
            page.locator(f"#event-{booking.pk} a").click()
            box = page.get_by_role("dialog")
            box.get_by_text("Show the items").click()
            expect(box.get_by_text("Hide the items")).to_be_visible()
            measured(f"the box of event {booking.number}, opened at {width}")
    page.goto(reverse("home:home") + f"?month={(now - timedelta(days=60)):%Y-%m}")
    expect(page.locator(".calendar").get_by_role("link", name="Today")).to_be_visible()
    measured("Home with a past month")

    # A day whose load is not back yet, for the Owner and for the Godown Manager.
    godown = MembershipFactory(business=business, role=GODOWN)
    was_due = now - timedelta(days=3)
    for user in (owner.user, godown.user):
        sign_in(page.context, user)
        page.goto(reverse("home:day") + f"?day={was_due:%Y-%m-%d}")
        expect(page.get_by_text("Until then its pieces stay held")).to_be_visible()
        measured(f"a day with a late load, for {user.first_name}")
        page.goto(reverse("home:home") + f"?month={was_due:%Y-%m}")
        expect(page.locator(".calendar__day--open .calendar__mark")).to_have_count(1)
        measured(f"Home with an open day, for {user.first_name}")

    # The next steps of the godown, from the day they are due, with everything they can say.
    waits = trip({dish: 1, tray: 90}, 0, 2, name=long)
    print_sheet(*office.place, waits.pk, uuid.uuid7(), owner.user, now=now - timedelta(hours=1))
    office.change(waits, now=now, changes={"site_manager": long})
    second = trip({tray: 7}, -1, 1, borrowed={uuid.uuid7(): fountain})
    office.leaves(second, now=now - timedelta(days=1))
    office.change(second, now=now, pieces={tray.pk: Edit(7, 1200)})
    due_back = trip({tray: 5}, -2, 0)
    office.leaves(due_back, now=now - timedelta(days=2))
    for booking, said in (
        (waits, "The Loading Sheet is not right any more."),
        (second, "wait for a second trip"),
        (due_back, "Start the return check"),
    ):
        for width in (PHONE, LAPTOP):
            set_width(page, width)
            page.goto(reverse("home:home"))
            page.locator(f"#event-{booking.pk} a").click()
            box = page.get_by_role("dialog")
            expect(box.get_by_text(said)).to_be_visible()
            measured(f"the next step of event {booking.number}, opened at {width}")
        if booking != due_back:
            box.get_by_role("link", name="Mark Out").click()
            box = page.get_by_role("dialog", name="Mark Out")
            box.get_by_text("Some lines loaded differently").click()
            measured(f"Mark Out of event {booking.number} over Home")

    none_of(measured.problems)


def test_the_godown_in_every_state(page, sign_in, owner, business, measured):
    """What the timetable and a load show only in some states: late, a second trip, long names, a
    count that is refused, and what is said after a load that the stock did not have."""
    yard = Yard(branch=owner.branch)
    long = "Conventioncentretown" * 4
    dish, tray = yard.item(10, name="Chafing dish, steel"), yard.item(2500, name=long)
    now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)
    borrowed = {"name": long, "lender": long, "pieces": 1200, "rent": Decimal(9)}

    def trip(pieces, start, end, **more):
        customer = CustomerFactory(business=business, name=long)
        starts, ends = now + timedelta(days=start), now + timedelta(days=end)
        return yard.trip(
            pieces, starts, ends, now=starts - timedelta(hours=1), **more | {"customer": customer}
        )

    late = trip({dish: 5}, -5, -3, event=long)
    yard.leaves(late, now=late.loading_at)
    yard.change(late, now=now - timedelta(days=4), pieces={dish.pk: Edit(5, 6)})
    waits = trip({dish: 1, tray: 1200}, -2, 2, borrowed={uuid.uuid7(): borrowed})
    sign_in(page.context, owner.user)

    page.goto(reverse("godown:godown"))
    expect(page.get_by_role("region", name="Late")).to_be_visible()
    expect(page.get_by_text("Second trip")).to_be_visible()
    measured("the timetable with late loads and a second trip")
    page.goto(reverse("bookings:booking", args=[late.pk]))
    expect(page.get_by_text("1 piece waits for a second trip.")).to_be_visible()
    measured("a load that is late, with a second trip")

    print_sheet(*yard.place, waits.pk, uuid.uuid7(), owner.user)
    yard.change(waits, now=now, changes={"site_manager": long})
    page.goto(reverse("godown:godown"))
    expect(page.get_by_text("Print the Loading Sheet again")).to_be_visible()
    measured("the timetable with a Loading Sheet that is not right any more")
    page.goto(reverse("godown:loading_sheet", args=[waits.pk]))
    expect(page.get_by_text("Print it again, as Copy 2.")).to_be_visible()
    measured("a Loading Sheet that is not right any more, with long names")

    page.goto(reverse("bookings:booking", args=[waits.pk]))
    expect(page.get_by_text("Print it again, as Copy 2.")).to_be_visible()
    measured("a booking whose Loading Sheet is not right any more")
    set_width(page, PHONE)
    page.get_by_role("link", name="Mark Out").click()
    box = page.get_by_role("dialog", name="Mark Out")
    box.get_by_text("Some lines loaded differently").click()
    measured("the lines of a load")
    count = box.get_by_role("textbox", name="Loaded, Chafing dish, steel")
    count.fill("6.5")
    box.get_by_role("button", name="Mark Out with these counts").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("a count that is no whole number")
    count.fill("9")
    box.get_by_role("button", name="Mark Out with these counts").click()
    expect(page.get_by_text("More left than the stock says is there")).to_be_visible()
    page.wait_for_load_state()
    measured("a load that the stock did not have")
    page.goto(reverse("godown:delivery_list", args=[waits.pk]))
    measured("a delivery list with long names")
    page.goto(reverse("bookings:booking", args=[waits.pk]))
    page.get_by_role("link", name="Undo Out").click()
    expect(page.get_by_role("dialog", name="Undo this Out?")).to_be_visible()
    measured("the question before an undo")

    page.goto(reverse("bookings:time_back", args=[waits.pk]))
    form = page.locator("#time-back")
    form.evaluate("form => (form.noValidate = true)")
    page.get_by_label("Back, expected").fill(f"{now - timedelta(days=1):%Y-%m-%dT%H:%M}")
    form.get_by_role("button", name="Save").click()
    expect(form.locator(".field__error")).to_be_visible()
    measured("a time back that has passed")

    none_of(measured.problems)


def test_the_estimate_form_in_every_state(page, sign_in, owner, business, measured, listening):
    """What New estimate and Edit show only after something is typed: what a search finds, the
    boxes of a new customer and a new venue, a short item with who holds it, and what is refused."""
    office = Office(branch=owner.branch)
    long = "Conventioncentretown" * 4
    dish = office.item(1500, name="Chafing dish, steel")
    office.item(20, name=long)
    holder = CustomerFactory(business=business, name=long, place=long, phone="+919000000041")
    day = timezone.localdate() + timedelta(days=20)
    office.booked({dish: 1400}, first_day=day, now=None, customer=holder)
    for _ in range(8):
        CustomerFactory(business=business, name=long, place=long)
    sign_in(page.context, owner.user)

    page.goto(reverse("bookings:new_estimate", args=[uuid.uuid7()]))
    form = listening(page.locator("#estimate"))
    form.get_by_label("Find a customer").fill(long)
    expect(form.get_by_text("3 more match.")).to_be_visible()
    form.get_by_label("Venue", exact=True).fill("sample")
    expect(form.locator("#found-venues .found__one").first).to_be_visible()
    form.get_by_label("Event date").fill(f"{day:%Y-%m-%d}")
    form.get_by_label("Add an item").fill("chafing")
    form.locator("#found-items .found__one").click()
    expect(form.locator(".form-line")).to_be_visible()
    form.get_by_label("Add an item").fill(long)
    expect(form.locator("#found-items .found__one")).to_be_visible()
    measured("the estimate form with three searches")
    form.locator("#found-items .found__one").click()
    form.get_by_role("textbox", name="Pieces of Chafing dish").fill("1200")
    expect(form.get_by_text("1,100 short.")).to_be_visible()
    form.locator("summary").click()
    form.get_by_role("button", name="Add a borrowed item").click()
    expect(form.get_by_label("Whose it is")).to_be_visible()
    form.get_by_role("button", name="Add a customer").click()
    form.get_by_label("Phone, if you want").fill(holder.phone)
    form.get_by_role("button", name="Add a venue").click()
    form.get_by_text("This is the customer's own home").click()
    form.get_by_label("Town", exact=True).fill(long)
    form.get_by_role("button", name="Save estimate").click()
    expect(form.get_by_role("button", name="Pick this customer")).to_be_visible()
    measured("the estimate form, refused")
    form.get_by_role("button", name="Pick this customer").click()
    expect(form.locator(".picked")).to_be_visible()
    form.get_by_role("button", name=re.compile("^Borrow ")).click()
    expect(form.get_by_label("Whose it is")).to_have_count(2)
    measured("the estimate form with a long name picked")
    set_width(page, PHONE)
    page.locator(".tabbar").get_by_role("link", name="Availability").click()
    expect(page.locator("#leave-card")).to_be_visible()
    measured("the question before a half typed form is left")

    # Another tab saved the form with this address meanwhile.
    key = uuid.uuid7()
    page.goto(reverse("bookings:new_estimate", args=[key]))
    office.make({dish: 1}, key=key, first_day=day, now=None, customer=holder)
    form.get_by_label("What is it").fill("Wedding")
    form.get_by_role("button", name="Save estimate").click()
    expect(form.get_by_text("This page made number")).to_be_visible()
    measured("the estimate form that made one already")

    none_of(measured.problems)


def test_the_form_of_a_booking_that_left_in_every_state(
    page, sign_in, owner, business, measured, listening
):
    """Edit once a booking is Out, Back or Billed: what stands as plain text there, a second trip
    that is short, and what is refused."""
    yard = Yard(branch=owner.branch)
    long = "Conventioncentretown" * 4
    dish, tray = yard.item(1500, name="Chafing dish, steel"), yard.item(20, name=long)
    now = timezone.now()
    customer = CustomerFactory(business=business, name=long, place=long)
    borrowed = {"name": long, "lender": long, "pieces": 1200, "rent": Decimal(99999)}

    def left(pieces, status=Status.OUT):
        booking = yard.trip(
            pieces,
            now - timedelta(hours=2),
            now + timedelta(days=3),
            now=now - timedelta(days=1),
            customer=customer,
            event=long,
            borrowed={uuid.uuid7(): borrowed},
        )
        yard.leaves(booking, now=now)
        return booking if status == Status.OUT else move_to(booking, status, now)

    out = left({dish: 1200, tray: 1})
    yard.trip({dish: 200}, now + timedelta(days=1), now + timedelta(days=2), now=now)
    sign_in(page.context, owner.user)

    page.goto(reverse("bookings:edit", args=[out.pk]))
    form = listening(page.locator("#estimate"))
    measured("the form of a booking that is Out")
    form.get_by_role("textbox", name="Pieces of Chafing dish").fill("1450")
    expect(form.get_by_text("150 short.")).to_be_visible()
    form.get_by_role("button", name="Add a borrowed item").click()
    expect(form.get_by_label("Whose it is")).to_be_visible()
    form.get_by_role("textbox", name=f"Pieces of {long}").fill("0")
    form.get_by_role("button", name="Save the changes").click()
    expect(form.get_by_text("1 left the godown already, so it cannot be less.")).to_be_visible()
    measured("the form of a booking that is Out, refused")
    for status in (Status.BACK, Status.BILLED):
        page.goto(reverse("bookings:edit", args=[left({dish: 1}, status).pk]))
        expect(page.get_by_label("Cost to us for one, if known")).to_be_visible()
        measured(f"the form of a booking that is {status}")

    none_of(measured.problems)


def test_the_money_of_a_booking_in_every_state(page, sign_in, owner, business, measured):
    """What the Money card and the boxes of a payment show only in some states: big sums, corrected
    payments, two ways, what is refused, and a cancelled booking that was paid on."""
    desk = Desk(branch=owner.branch)
    long = "Internationalbanktransferreference" * 2
    now = timezone.now()

    def trip(pieces, **more):
        times = (now + timedelta(days=5), now + timedelta(days=7))
        customer = CustomerFactory(business=business)
        return desk.trip(pieces, *times, now=now, customer=customer, **more)

    borrowed = {"name": "Fountain", "lender": "Lotus", "pieces": 3, "rent": Decimal(9)}
    dear = desk.item(9999, rent=Decimal("9999.50"))
    booking = trip({dear: 9999}, borrowed={uuid.uuid7(): borrowed})
    desk.pay(booking, cash("12345678.50"), upi("2000", long), now=now, day=1)
    (back,), _now = desk.pay(booking, cheque(5000, long), now=now, day=2)
    desk.correct(back, why="cheque_back", note=long, now=now)
    cancelled = trip({desk.item(5): 1})
    desk.pay(cancelled, cash(900000), now=now, day=1)
    sign_in(page.context, owner.user)

    def open_page(booking):
        page.goto(reverse("bookings:booking", args=[booking.pk]))

    open_page(booking)
    money = page.get_by_role("region", name="Money")
    money.get_by_text("Show who typed them, 1 corrected").click()
    expect(money.get_by_text("The cheque came back.")).to_be_visible()
    measured("the money of a booking, with a corrected payment")
    set_width(page, PHONE)
    page.get_by_role("link", name="Add payment").click()
    box = page.get_by_role("dialog")
    box.get_by_text("Part paid another way").click()
    box.get_by_label("Amount paid another way").fill("1,000")
    box.get_by_label("Date").fill("")
    box.get_by_role("button", name="Save payment").click()
    expect(box.locator(".field__error")).to_have_count(4)
    measured("a payment in two ways, refused")
    open_page(booking)
    set_width(page, PHONE)
    money.get_by_role("link", name="UPI").click()
    box.get_by_role("button", name="Correct this payment").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("a correction with no reason")
    box.get_by_text("It was for another booking").click()
    expect(box.get_by_label("Amount, in rupees")).to_be_hidden()
    measured("a payment that is taken off")
    open_page(cancelled)
    set_width(page, PHONE)
    page.get_by_role("link", name="Cancel this booking").click()
    expect(box.get_by_text("was paid on it.")).to_be_visible()
    measured("a cancel of a booking that was paid on")
    charges = {Charge.TRANSPORT: Decimal("9999999999.99")}
    save_charges(*desk.place, cancelled.pk, charges=charges)
    desk.cancel(cancelled, now=now)
    open_page(cancelled)
    expect(page.get_by_text("Paid on it")).to_be_visible()
    measured("a cancelled booking that was paid on")

    none_of(measured.problems)


def test_accounts_in_every_state(page, sign_in, owner, business, measured):
    """What Accounts and its boxes show only in some states: long names and big sums in each card,
    money that went back, a late payment, what each choice asks for, what is refused, a booking that
    was paid too much, an estimate whose date has passed, and a cancelled booking whose money is all
    gone."""
    till = Till(branch=owner.branch)
    long = "Internationaleventmanagementcompany" * 2
    customer = CustomerFactory(business=business, name=long)
    now = timezone.now()
    dear = till.item(9999, rent=Decimal("9999.50"))

    def booked(start, pieces=9999):
        times = (now + timedelta(days=start), now + timedelta(days=start + 1))
        made = now + timedelta(days=min(start, 0) - 1)
        more = {"customer": customer, "event": long}
        return till.trip({dear: pieces}, *times, now=made, **more)

    def counted(start):
        booking = booked(start)
        till.leaves(booking, now=now + timedelta(days=start))
        till.counted(booking, now=now + timedelta(days=start + 1))
        return booking

    cancelled = booked(5)
    till.pay(cancelled, cash("12345678.50"), upi("2000", long), now=now, day=1)
    till.cancel(cancelled, now=now)
    till.money_back(cancelled, cash("1234567.50", long), day=1, now=now)
    due, too_much, _to_make = counted(-9), counted(-6), counted(-3)
    till.pay(too_much, cheque("99990001.75", long), now=now, day=1)
    for one in (due, too_much):
        till.bill(one, now=now)
    till.pay(due, upi(7), now=now, day=2)
    passed = till.trip(
        {dear: 1},
        now - timedelta(days=4),
        now - timedelta(days=3),
        booked=False,
        now=now - timedelta(days=5),
        customer=customer,
        event=long,
    )
    till.pay(passed, cash("12345678.50"), now=now, day=1)
    sign_in(page.context, owner.user)

    def open_the_box(booking):
        set_width(page, PHONE)
        address = reverse("bills:money_to_give_back", args=[booking.pk, uuid.uuid7()])
        page.goto(reverse("bills:accounts"))
        key = address.split("/")[2]
        page.locator(f'a[hx-get*="{key}/money-to-give-back"]').click()

    page.goto(reverse("bills:accounts"))
    expect(page.get_by_role("region", name="Money to give back").get_by_role("link")).to_have_count(
        3
    )
    measured("Accounts with long names and big sums")
    page.goto(f"{reverse('bills:payments')}?month=2026-12")
    expect(page.get_by_text("Given back:")).to_be_visible()
    measured("a month of payments with long names and big sums")

    box = page.get_by_role("dialog")
    open_the_box(cancelled)
    box.get_by_role("button", name="Save").click()
    expect(box.get_by_text("Pick what happens to it.")).to_be_visible()
    measured("money that waits, with no choice")
    box.get_by_text("Give it back").click()
    box.get_by_label("Date").fill("")
    box.get_by_label("How much of it").fill("1,000")
    box.get_by_role("button", name="Save").click()
    expect(box.locator(".field__error")).to_have_count(2)
    measured("money given back, refused")
    box.get_by_text("Keep it").click()
    measured("money that is kept")
    box.get_by_text("Move it", exact=True).click()
    expect(box.get_by_label("Move it to")).to_be_visible()
    measured("money that is moved")
    open_the_box(too_much)
    expect(box.get_by_text("Paid above the final bill")).to_be_visible()
    measured("money above a final bill")
    open_the_box(passed)
    expect(box.get_by_text("Left on an estimate whose date has passed")).to_be_visible()
    measured("money on an estimate whose date has passed")
    page.goto(reverse("bookings:booking", args=[passed.pk]))
    expect(page.get_by_text("Its date has passed and nobody booked it")).to_be_visible()
    measured("an estimate whose date has passed, with money on it")

    for address in ("bookings:booking", "bills:final_bill"):
        page.goto(reverse(address, args=[too_much.pk]))
        expect(page.get_by_role("link", name="Give back or move")).to_be_visible()
        measured(f"{address} of one that was paid too much")
    till.move(cancelled, due, 1000, now=now)
    till.keep(cancelled, till.waits(cancelled), now=now)
    page.goto(reverse("bookings:booking", args=[cancelled.pk]))
    money = page.get_by_role("region", name="Money")
    expect(money.get_by_text("Left on it")).to_be_visible()
    measured("a cancelled booking whose money is all gone")
    set_width(page, PHONE)
    money.get_by_role("link", name=f"Moved to booking {due.number}").click()
    expect(box.get_by_text("It counts no more on either booking.")).to_be_visible()
    measured("a move to correct")

    none_of(measured.problems)


def test_the_final_bill_in_every_state(page, sign_in, owner, business, measured, listening):
    """What the final bill and its boxes show only in some states: a price that is not known, what
    is refused, the round-off, the question, the bill that is made, one that was cancelled, and a
    piece that is found. With long names and big sums."""
    till = Till(branch=owner.branch)
    long = "Conventioncentretown" * 4
    now = timezone.now()
    dear = till.item(9999, name=long, rent=Decimal("9999.50"), purchase_price=Decimal(99999))
    lamp = till.item(20, name="Brass lamp", purchase_price=None)
    BusinessDetailsFactory(business=business, how_to_pay="samplebank" * 25, made_by=owner.user)

    def counted(pieces, differs, **more):
        starts, ends = now - timedelta(days=3), now - timedelta(days=1)
        customer = CustomerFactory(business=business, name=long)
        booking = till.trip(pieces, starts, ends, now=starts, customer=customer, **more)
        till.leaves(booking, now=starts)
        till.counted(booking, differs, now=now)
        return booking

    fountain = {"name": f"Fountain{long}", "lender": long, "pieces": 3, "rent": Decimal(9)}
    waits = counted({lamp: 5}, {"Brass lamp": (4, 0)}, borrowed={uuid.uuid7(): fountain})
    booking = counted({dear: 1200}, {long: (1100, 7)}, event=long)
    till.pay(booking, cash("1234567.50"), now=now, day=1)
    sign_in(page.context, owner.user)

    def open_bill(booking):
        page.goto(reverse("bills:final_bill", args=[booking.pk]))

    open_bill(waits)
    expect(page.get_by_text("No price yet: Brass lamp.")).to_be_visible()
    measured("a final bill that waits for a price")
    open_bill(booking)
    form = listening(page.locator("#final-bill"))
    form.get_by_label("Transport").fill("1,500")
    form.get_by_label("Discount").fill("33333333333")
    expect(page.locator("#bill-answer .field__error")).to_have_count(2)
    measured("a final bill while its boxes are wrong")
    form.get_by_role("button", name="Save the charges").click()
    expect(page.locator(".amounts__error")).to_have_count(2)
    measured("a final bill, refused")
    form.get_by_label("Transport").fill("99999.50")
    form.get_by_label("Discount").fill("3")
    expect(form.get_by_role("group", name="Round-off")).to_be_visible()
    measured("a final bill with its round-off")
    form.get_by_role("button", name="Make the final bill").click()
    box = page.get_by_role("dialog", name="Make the final bill")
    expect(box).to_be_visible()
    measured("the question before a final bill is made")
    till.came_back(booking, long, whole=1, now=now)
    till.charge(booking, transport="9999999999.99")
    box.get_by_role("button", name="Make this bill").click()
    expect(box.get_by_text("so no bill was made")).to_be_visible()
    expect(box.get_by_text("was saved meanwhile")).to_be_visible()
    measured("a final bill that moved meanwhile")
    box.get_by_role("button", name="Make this bill").click()
    expect(page.get_by_text(re.compile(r"Final bill \d\d-\d\d/0001 is made\."))).to_be_visible()
    page.wait_for_load_state()
    measured("a final bill that is made")
    set_width(page, PHONE)
    page.get_by_role("link", name="Cancel this bill").click()
    box = page.get_by_role("dialog", name="Cancel this bill")
    box.locator("form").evaluate("form => (form.noValidate = true)")
    box.get_by_role("button", name="Cancel this bill").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("a cancel of a final bill with no reason")

    page.goto(reverse("bookings:booking", args=[booking.pk]))
    expect(page.get_by_text("is still to pay.")).to_be_visible()
    measured("a billed booking with charged pieces")
    set_width(page, PHONE)
    page.get_by_role("link", name="Found").click()
    box = page.get_by_role("dialog", name="Found")
    box.get_by_role("textbox").fill("2000")
    box.get_by_role("button", name="Save").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("more found than were charged")
    box.get_by_role("textbox").fill("2")
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved: 2 were found")).to_be_visible()
    page.wait_for_load_state()
    measured("a billed booking with found pieces")
    page.get_by_role("link", name=re.compile("^Undo ?,")).last.click()
    expect(page.get_by_text("They leave the stock again then")).to_be_visible()
    measured("the question before Found is undone")

    till.cancel_bill(till.the_bill(booking), note=long, now=now)
    open_bill(booking)
    expect(page.get_by_text("was cancelled.")).to_be_visible()
    measured("a final bill after one that was cancelled")
    page.get_by_role("link", name="See the cancelled bill").click()
    expect(page.locator(".paper__cancelled")).to_be_visible()
    measured("a cancelled final bill")
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    expect(page.get_by_text("Make a new one when it is right.")).to_be_visible()
    measured("a booking whose final bill was cancelled")
    till.bill(booking, now=now)
    day = f"{booking.first_day:%Y-%m-%d}"
    page.goto(f"{reverse('home:day')}?day={day}")
    expect(page.get_by_text("Balance due")).to_be_visible()
    measured("a day of the calendar with a balance")
    till.cancel_bill(till.the_bill(booking), now=now)
    till.pay(booking, cash("9999999999.99"), now=now, day=1)
    till.bill(booking, now=now)
    open_bill(booking)
    expect(page.get_by_text("Paid, and to give back")).to_be_visible()
    measured("a final bill with money to give back")
    page.goto(reverse("bookings:bookings") + "?show=billed")
    expect(page.get_by_text("Paid", exact=True)).to_be_visible()
    measured("the bookings that are billed")

    none_of(measured.problems)


def test_the_overview_in_every_state(page, sign_in, owner, business, measured):
    """What the Overview shows only with much to say: every kind of work with more than four rows,
    long names, big amounts, a month where more was given back than received. And with nothing."""
    sign_in(page.context, owner.user)
    BusinessDetailsFactory(business=business)
    overview = reverse("home:overview")
    page.goto(overview)
    expect(page.get_by_text("Nothing needs you today.")).to_be_visible()
    measured("the Overview with nothing in it")

    address, add_row = WITH_ROWS["home:overview"](owner)
    for _ in range(6):
        add_row()
    office = Yard(branch=owner.branch)
    long = "Conventioncentretown" * 4
    today = timezone.localdate()
    customer = CustomerFactory(business=business, name=long)
    dish = office.item(1000, name=long, rent=Decimal("98765.50"))
    office.booked({dish: 900}, first_day=today, customer=customer, now=timezone.now())
    office.lose(dish, 900)
    PaymentFactory(
        branch=owner.branch,
        booking__customer=customer,
        kind=Kind.GIVEN_BACK,
        amount=Decimal("87654321.50"),
    )
    page.goto(address)
    for fold in page.locator(".needs-more summary").all():
        fold.click()
    expect(page.locator(".needs-more[open]")).to_have_count(6)
    expect(page.get_by_text("−₹8,76,")).to_be_visible()
    measured("the Overview with much to say")
    # A figure that leaves its tile never makes the page scroll, so nothing above would see it.
    for width in WIDTHS:
        set_width(page, width)
        for figure in page.locator(".stat__value").all():
            tile = figure.locator("xpath=..").bounding_box()
            words = figure.evaluate(
                "one => { const all = document.createRange(); all.selectNodeContents(one);"
                " return all.getBoundingClientRect().right }"
            )
            assert words < tile["x"] + tile["width"], (width, figure.inner_text())
    page.goto(f"{address}?month={today + timedelta(days=62):%Y-%m}")
    expect(page.get_by_role("link", name="This month")).to_be_visible()
    measured("the Overview at another month")

    none_of(measured.problems)


def test_the_return_check_in_every_state(page, sign_in, owner, business, measured):
    """What a count, and what is gone from it, show only in some states: the two numbers of a line,
    a count that is refused, one that is done again, and every box of what comes back later. With
    long names and a load of thousands."""
    yard = Yard(branch=owner.branch)
    long = "Conventioncentretown" * 4
    dish, tray = yard.item(10, name="Chafing dish, steel"), yard.item(2500, name=long)
    now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)
    fountain = {"name": f"Fountain{long}", "lender": long, "pieces": 1200, "rent": Decimal(9)}
    booking = yard.trip(
        {dish: 1, tray: 2200},
        now - timedelta(days=3),
        now - timedelta(days=1),
        now=now - timedelta(days=4),
        customer=CustomerFactory(business=business, name=long),
        borrowed={uuid.uuid7(): fountain},
    )
    yard.leaves(booking, now=booking.loading_at)
    sign_in(page.context, owner.user)

    page.goto(reverse("godown:return_check", args=[booking.pk]))
    page.get_by_role("radio", name="It is back").check()
    expect(page.get_by_text("1 of 3 lines counted")).to_be_visible()
    for part, back in ((long, "1100"), ("Borrowed", "")):
        line = page.locator(".count").nth(1 if part == long else 2)
        line.get_by_role("radio", name="Not all, or broken").check()
        line.get_by_role("textbox").first.fill(back)
    expect(page.locator("[data-missing]", has_text="1,100")).to_be_visible()
    measured("a count that is half done")
    page.locator(".count").nth(1).get_by_role("textbox").first.fill("2300")
    for box in page.locator(".count").nth(2).get_by_role("textbox").all():
        box.fill("1100")
    page.locator(".count").nth(1).get_by_role("textbox").last.fill("0")
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Only 2,200 went out.")).to_be_visible()
    measured("a count that is refused")
    page.locator(".count").nth(1).get_by_role("textbox").first.fill("1100")
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Counted: 1,200 missing, 1,100 broken.")).to_be_visible()
    page.wait_for_load_state()
    measured("a booking with missing and broken pieces")
    page.get_by_role("link", name="Count again").click()
    expect(page.get_by_text("What you save now takes the place")).to_be_visible()
    measured("a count that is done again")

    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Came back").first.click()
    box = page.locator("dialog#box")
    box.get_by_role("textbox").first.fill("2000")
    box.get_by_role("button", name="Save").click()
    expect(box.get_by_text("Only 1,100 missing.")).to_be_visible()
    measured("more come back than are missing")
    box.get_by_role("textbox").first.fill("400")
    box.get_by_role("textbox").last.fill("5")
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("came back whole, and 5 broken.")).to_be_visible()

    other = yard.trip(
        {tray: 1},
        now - timedelta(days=2),
        now - timedelta(days=1),
        now=now - timedelta(days=4),
        borrowed={uuid.uuid7(): fountain | {"pieces": 3}},
    )
    yard.leaves(other, now=other.loading_at)
    yard.counted(other, now=now)
    yard.give_back(other, fountain["name"], 1, now=now)
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    expect(page.get_by_role("heading", name="Came back later")).to_be_visible()
    measured("pieces that came back later")
    page.get_by_role("link", name=re.compile("^Undo ?,")).click()
    expect(box.get_by_text("400 whole, 5 broken")).to_be_visible()
    measured("the question before Came back is undone")
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Type what one costs").first.click()
    box.get_by_role("textbox").fill("9,000")
    box.get_by_role("button", name="Save").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("a price that is no amount")
    box.get_by_role("textbox").fill("99999")
    box.get_by_role("button", name="Save").click()
    page.get_by_role("link", name="Send the bill").click()
    expect(page.get_by_role("heading", name="Missing & Damage bill")).to_be_visible()
    measured("a Missing & Damage bill with long names")

    page.goto(reverse("bookings:booking", args=[other.pk]))
    expect(page.get_by_role("heading", name="Given back to their owner")).to_be_visible()
    measured("a borrowed item, given back in parts")
    page.get_by_role("link", name="Given back").click()
    box.get_by_role("textbox").fill("3")
    box.get_by_role("button", name="Save").click()
    expect(box.locator(".field__error")).to_be_visible()
    measured("more given back than is left")
    page.goto(reverse("bookings:booking", args=[other.pk]))
    page.get_by_role("link", name=re.compile("^Undo ?,")).click()
    expect(box.get_by_role("button", name="Undo")).to_be_visible()
    measured("the question before Given back is undone")
    page.goto(reverse("godown:godown"))
    expect(page.get_by_role("region", name="Borrowed items to give back")).to_be_visible()
    measured("the godown with what is gone and what is borrowed")
    for name in ("stock:stock", "home:availability"):
        page.goto(reverse(name))
        expect(page.get_by_text("missing").first).to_be_visible()
        measured(f"{name} with thousands missing and broken")

    none_of(measured.problems)


def test_the_notices_about_pieces_that_went_out_again(page, sign_in, owner, business, measured):
    """A new count that takes more than the stock has, and an undo that is refused because the
    pieces are out with another load."""
    yard = Yard(branch=owner.branch)
    long = "Conventioncentretown" * 4
    tray = yard.item(2500, name=long)
    now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)

    def leaves(pieces, start, end):
        starts, ends = now + timedelta(days=start), now + timedelta(days=end)
        booking = yard.trip({tray: pieces}, starts, ends, now=starts - timedelta(hours=1))
        yard.leaves(booking, now=starts)
        return booking

    booking = leaves(2000, -5, -3)
    yard.counted(booking, now=now - timedelta(days=3))
    leaves(2500, -2, 2)
    sign_in(page.context, owner.user)
    set_width(page, PHONE)

    page.goto(reverse("godown:return_check", args=[booking.pk]))
    page.get_by_role("radio", name="Not all, or broken").check()
    page.locator(".count").get_by_role("textbox").first.fill("1500")
    page.locator(".count").get_by_role("textbox").last.fill("0")
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("More pieces are out, missing or broken than")).to_be_visible()
    page.wait_for_load_state()
    measured("a new count that takes more than the stock has")

    yard.came_back(booking, long, whole=500, now=timezone.now())
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name=re.compile("^Undo ?,")).click()
    page.locator("dialog#box").get_by_role("button", name="Undo").click()
    expect(page.get_by_text("Only 0 of them are in the godown now")).to_be_visible()
    page.wait_for_load_state()
    measured("an undo that is refused because the pieces are out again")

    none_of(measured.problems)


def test_a_page_with_a_problem_is_caught(page, measured):
    """Proves that each measure finds what it must, on a page that has every problem."""
    wrong = """<!doctype html><title>Wrong</title>
      <style>
        body { margin: 0; background: #fff; }
        button, input { min-width: 60px; height: 48px; border: 1px solid #000; }
        @media (prefers-color-scheme: dark) { .late { color: #eee; } }
      </style>
      <p style="color: #999">Pale words</p>
      <p class="late">Pale in the dark</p>
      <p style="color: #999"><span class="days__one--past" aria-hidden="true">Past day</span>
        <span class="days__one--past">Past day read out</span>
        <span class="calendar__outside" aria-hidden="true">Next month</span></p>
      <p><input aria-label="No edge" style="border-color: #eee"></p>
      <p><input aria-label="No border" style="border: 0"></p>
      <p role="group" style="border: 1px solid #000">
        <input aria-label="Edge of its group" style="border: 0"></p>
      <p role="group" style="border: 1px solid #eee">
        <input aria-label="Pale edge of its group" style="border: 0"></p>
      <p><input aria-label="Pale typed" value="Pale" style="color: #ccc"></p>
      <p><select aria-label="Pale pick" style="color: #ccc"><option>Pale</option></select></p>
      <p><input aria-label="Pale example" placeholder="Like this" class="pale">
        <style>.pale::placeholder { color: #bbb; }</style></p>
      <p><button style="min-width: 0; width: 30px; height: 30px">x</button></p>
      <p><button style="min-width: 0; width: 43px; height: 43px">y</button></p>
      <p><button style="min-width: 0; width: 44px; height: 44px">z</button></p>
      <p><button class="calendar__day" style="min-width: 0; width: 40px">d</button></p>
      <p><button class="calendar__day" style="min-width: 0; width: 36px">e</button></p>
      <p><button class="btn" style="width: 80px">Two lines of words</button></p>
      <p class="num" style="width: 40px">12 345</p>
      <div class="stat" style="width: 50px"><p class="stat__value"
        style="margin: 0; white-space: nowrap">12,34,56,789</p></div>
      <p id="same">One</p><p id="same">Two</p>
      <div style="width: 1000px">Too wide</div>"""
    page.route("**/wrong/", lambda route: route.fulfill(body=wrong, content_type="text/html"))
    page.goto("/wrong/")

    measured("wrong")

    def found(words, look="light", width=320):
        return any(f"{width} {look}: {words}" in problem for problem in measured.problems)

    assert found('text contrast: p "Pale words"')
    assert found('text contrast: p.late "Pale in the dark"', "dark")
    assert not found('text contrast: p.late "Pale in the dark"')
    assert not found('text contrast: span.days__one--past "Past day"')
    assert found('text contrast: span.days__one--past "Past day read out"')
    assert not found('text contrast: span.calendar__outside "Next month"')
    assert found('box edge: input "No edge"')
    assert found('box edge: input "No border"')
    assert not found('box edge: input "Edge of its group"')
    assert found('box edge: input "Pale edge of its group"')
    assert found('typed text contrast: input "Pale typed"')
    assert found('typed text contrast: select "Pale pick"')
    assert not found('typed text contrast: input "No edge"')
    assert found('example text contrast: input.pale "Pale example"')
    assert found('tap under 44 pixels: button "x" 30 by 30')
    assert found('tap under 44 pixels: button "y" 43 by 43')
    assert not found('tap under 44 pixels: button "z"')
    # A day of the calendar may be narrower only where seven of 44 pixels have no room.
    assert not found('tap under 44 pixels: button.calendar__day "d"')
    assert found('tap under 44 pixels: button.calendar__day "d" 40 by 48', width=375)
    assert found('tap under 44 pixels: button.calendar__day "e" 36 by 48')
    assert found('button\'s words on two lines: button.btn "Two lines of words"')
    assert found('figure on two lines: p.num "12 345"')
    assert found('figure past the edge of its tile: p.stat__value "12,34,56,789"')
    assert found('id used 2 times: p#same "One"; p#same "Two"')
    assert found("sideways scroll: 680 pixels")
