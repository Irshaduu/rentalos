"""Home in a real browser (docs/rules/bookings.md, Home): a card and a day open their box over the
page, the next part of the list comes in its place, and what a box saves shows on the page under it.
"""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.tests.factories import VenueFactory
from apps.customers.tests.factories import CustomerFactory
from apps.godown.tests.conftest import Yard
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

HOME = reverse("home:home")
MAP = "https://maps.app.goo.gl/sample"


@pytest.fixture
def yard(owner):
    """The office, with the loads of its godown."""
    return Yard(branch=owner.branch)


@pytest.fixture
def event_in(office):
    """An event some days from now, of a customer with this name."""
    tray = office.item(1000, name="Tray")

    def make(days, name):
        return office.booked(
            {tray: 40},
            first_day=timezone.localdate() + timedelta(days=days),
            now=timezone.now(),
            customer=CustomerFactory(business=office.business, name=name),
        )

    return make


def test_a_map_link_added_in_the_box_shows_on_the_cards_under_it(owners_page, event_in, listening):
    page = owners_page
    event_in(4, "Pearl Events")
    event_in(5, "Lotus Events")
    page.goto(HOME)
    expect(page.locator(".map-sign")).to_have_count(0)
    card = page.locator(".event", has_text="Lotus Events")

    # A tap anywhere on the card, also on the marks of its trip.
    card.scroll_into_view_if_needed()
    mark = card.locator(".trip__dot").nth(1).bounding_box()
    page.mouse.click(mark["x"] + mark["width"] / 2, mark["y"] + mark["height"] / 2)
    box = page.get_by_role("dialog", name="Lotus Events")
    expect(box.get_by_text("No map link yet.")).to_be_visible()
    before = page.evaluate("window.scrollY")
    box.get_by_role("link", name="Add a map link").click()
    form = listening(page.get_by_role("dialog", name="Add a map link"))
    form.get_by_role("link", name="Back").click()
    expect(box.get_by_text("No map link yet.")).to_be_visible()
    box.get_by_role("link", name="Add a map link").click()
    form = listening(form)
    form.get_by_role("textbox").fill(MAP)
    form.get_by_role("button", name="Save the link").click()

    # The event's box again, and both cards of the place have the sign.
    expect(box.get_by_text("has this map link now")).to_be_visible()
    expect(box.get_by_role("link", name="Map")).to_have_attribute("href", MAP)
    expect(page.locator(".map-sign")).to_have_count(2)
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()
    assert page.evaluate("window.scrollY") == before
    expect(page).to_have_url(re.compile(rf"{HOME}$"))


def test_the_next_part_comes_under_the_first_and_the_way_back_keeps_it(owners_page, event_in):
    page = owners_page
    event_in(3, "Pearl Events")
    event_in(20, "Lotus Events")
    event_in(40, "Tulip Events")
    page.goto(HOME)
    expect(page.locator(".event")).to_have_count(1)
    more = page.get_by_role("link", name="2 more events after")
    more.scroll_into_view_if_needed()
    before = page.evaluate("window.scrollY")

    more.click()

    # The page stays where it was, and the new card stands where the button stood.
    expect(page.locator(".event")).to_have_count(2)
    expect(page.get_by_role("link", name="1 more event after")).to_be_visible()
    assert abs(page.evaluate("window.scrollY") - before) < 5
    expect(page).to_have_url(re.compile(r"\?until="))

    page.locator(".event", has_text="Lotus Events").locator("a").click()
    page.get_by_role("dialog").get_by_role("link", name="Open the booking").click()
    expect(page.get_by_role("heading", name="Lotus Events", level=1)).to_be_visible()
    page.go_back()
    expect(page.locator(".event")).to_have_count(2)


def test_a_day_opens_its_box_and_a_row_its_booking(owners_page, event_in):
    page = owners_page
    booking = event_in(0, "Pearl Events")
    page.goto(HOME)

    # With the keyboard: a tap in Safari's engine gives a link no focus to come back to.
    today = page.locator(".calendar__day--ring")
    today.press("Enter")
    box = page.get_by_role("dialog")
    expect(box.get_by_text("Booking 1001")).to_be_visible()
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()
    expect(today).to_be_focused()
    today.click()
    box.get_by_role("link", name="Pearl Events").click()

    expect(page).to_have_url(re.compile(f"/bookings/{booking.pk}/$"))


def test_the_godown_marks_a_load_out_from_home_and_stays_there(
    page, sign_in, yard, listening, send_twice
):
    """The box of the event comes back after Mark Out, and the page under it is up to date."""
    person = MembershipFactory(branch=yard.branch, role=Role.GODOWN_MANAGER)
    sign_in(page.context, person.user)
    tonight = timezone.localtime().replace(hour=23, minute=59, second=0, microsecond=0)
    yesterday = timezone.now() - timedelta(days=1)
    dish = yard.item(20, name="Chafing dish")

    def trip(name, days):
        customer = CustomerFactory(business=yard.business, name=name)
        ends = tonight + timedelta(days=days)
        return yard.trip({dish: 8}, tonight, ends, now=yesterday, customer=customer)

    booking = trip("Pearl Events", 2)
    trip("Lotus Events", 3)
    page.goto(HOME)
    card = page.locator(".event", has_text="Pearl Events")
    card.scroll_into_view_if_needed()
    card.locator("a").click()
    event = page.get_by_role("dialog", name="Pearl Events")
    event.get_by_role("link", name="Mark Out").click()
    box = page.get_by_role("dialog", name="Mark Out")
    box.get_by_role("link", name="Back").click()
    event.get_by_role("link", name="Mark Out").click()
    listening(box).get_by_text("Some lines loaded differently").click()
    dishes = box.get_by_role("group", name="Loaded, Chafing dish")
    dishes.get_by_role("button", name="One less").click()
    sent = send_twice(page, box.get_by_role("button", name="Mark Out with these counts"))

    expect(event.get_by_text("It is Out, with 7 pieces.")).to_be_visible()
    expect(event.get_by_role("link", name="Delivery list")).to_be_visible()
    expect(event.get_by_role("link", name="Mark Out")).to_have_count(0)
    assert len(sent) == 1
    assert yard.parts(booking) == {"Chafing dish": (7, 7)}
    # The card under the box took its new look too, and the other one stayed as it was.
    expect(card.locator(".trip--out")).to_have_count(1)
    expect(page.locator(".trip--out")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(event).to_be_hidden()
    expect(page).to_have_url(re.compile(rf"{HOME}$"))


def test_share_copies_the_place_where_nothing_can_share(owners_page, event_in, office):
    page = owners_page
    office.venue.map_link = MAP
    office.venue.save()
    event_in(4, "Pearl Events")
    page.add_init_script(
        """Object.defineProperty(navigator, "share", { value: undefined });
        Object.defineProperty(navigator, "clipboard", {
          value: { writeText: async (text) => { window.copied = text; } },
        });"""
    )
    page.goto(HOME)
    page.locator(".event a").click()

    page.get_by_role("button", name="Share").click()

    expect(page.get_by_text("Location copied. Paste it in WhatsApp or a message.")).to_be_visible()
    copied = page.evaluate("window.copied")
    assert copied.startswith("Pearl Events, Wedding, ")
    assert copied.endswith(MAP)


def test_home_works_with_no_script(plain_page, event_in):
    page = plain_page
    event_in(3, "Pearl Events")
    event_in(20, "Lotus Events")
    page.goto(HOME)
    page.get_by_role("link", name="1 more event after").click()
    expect(page.locator(".event")).to_have_count(2)

    page.locator(".event", has_text="Lotus Events").locator("a").click()
    expect(page.get_by_role("heading", name="Lotus Events")).to_be_visible()
    page.get_by_role("link", name="Close").click()
    page.locator(".calendar__day--ring").click()
    expect(page.get_by_text("Nothing on this day.")).to_be_visible()
    page.get_by_role("link", name="Close").click()
    expect(page.locator(".event")).to_have_count(1)


def test_the_box_of_a_day_breaks_the_longest_names(owners_page, office):
    """A name or a place can be one word with no space, as long as its box takes."""
    page = owners_page
    page.set_viewport_size({"width": 320, "height": 700})
    day = timezone.localdate() + timedelta(days=5)
    office.booked(
        {office.item(5): 1},
        first_day=day,
        now=timezone.now(),
        event="E" * 100,
        venue=VenueFactory(business=office.business, name="V" * 100, town="T" * 100),
        customer=CustomerFactory(business=office.business, name="C" * 100),
    )
    address = f"{reverse('home:day')}?day={day.isoformat()}"
    too_wide = "one => one.scrollWidth - one.clientWidth"

    page.goto(address)
    assert page.evaluate(f"({too_wide})(document.documentElement)") <= 0

    page.goto(f"{HOME}?month={day:%Y-%m}")
    page.locator(f'a[href="{address}"]').click()
    box = page.get_by_role("dialog")
    expect(box.get_by_text("E" * 100)).to_be_visible()
    assert box.evaluate(too_wide) <= 0
