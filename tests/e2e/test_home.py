"""Home in a real browser (docs/rules/bookings.md, Home): a card and a day open their box over the
page, the next part of the list comes in its place, and what a box saves shows on the page under it.
"""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.tests.conftest import Office
from apps.customers.tests.factories import CustomerFactory

HOME = reverse("home:home")
MAP = "https://maps.app.goo.gl/sample"


@pytest.fixture
def office(owner):
    return Office(branch=owner.branch)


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
