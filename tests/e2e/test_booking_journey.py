"""The office's journey in a real browser: an estimate made on a phone becomes a booking and stands
on Home, and two people never promise the same pieces (docs/rules/bookings.md and
docs/rules/availability.md)."""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.models import Booking, Status
from apps.bookings.tests.conftest import Office
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

PHONE = {"width": 375, "height": 812}
A_WEEK = timedelta(days=7)


@pytest.fixture
def office(owner):
    return Office(branch=owner.branch)


@pytest.fixture
def dish(office):
    return office.item(10, name="Chafing dish", rent=Decimal("180.00"))


@pytest.fixture
def typed_estimate(office, listening, watching):
    """Types an estimate for an event in a week, as far as its two buttons, and waits until the
    page has every answer."""

    def fill(page, pieces):
        until_quiet = watching(page)
        listening(page.locator("#estimate"))
        page.get_by_label("Find a customer").fill(office.customer.name)
        customers = page.locator("#estimate-who").get_by_role("button")
        customers.filter(has_text=office.customer.name).click()
        expect(page.locator(".picked")).to_contain_text(office.customer.name)
        page.get_by_role("button", name="Nikah").click()
        page.get_by_label("Event date").fill(f"{timezone.localdate() + A_WEEK:%Y-%m-%d}")
        page.get_by_label("Venue", exact=True).fill(office.venue.name)
        venues = page.locator("#found-venues").get_by_role("button")
        venues.filter(has_text=office.venue.name).click()
        page.get_by_label("Add an item").fill("dish")
        page.locator("#found-items").get_by_role("button", name=re.compile("Chafing dish")).click()
        box = page.get_by_role("textbox", name="Pieces of Chafing dish")
        expect(box).to_be_focused()
        page.keyboard.type(str(pieces))
        expect(page.locator("#estimate-total")).to_contain_text(f"{pieces} pieces")
        until_quiet()

    return fill


def test_an_estimate_made_on_a_phone_is_booked_and_stands_on_home(
    owners_page, office, dish, typed_estimate
):
    page = owners_page
    page.set_viewport_size(PHONE)
    page.goto(reverse("home:home"))
    expect(page.locator(".event")).to_have_count(0)
    page.get_by_role("link", name="Bookings").locator("visible=true").click()
    page.get_by_role("link", name="New estimate").click()
    typed_estimate(page, 6)
    page.get_by_role("button", name="Save estimate").click()
    expect(page.get_by_text("Saved. It is estimate 1001, not booked yet.")).to_be_visible()

    # An estimate promises nothing, so Home does not show it (AVAIL-3, HOME-1).
    page.get_by_role("link", name="Home").locator("visible=true").click()
    expect(page.locator(".calendar__day--ring")).to_be_visible()
    expect(page.locator(".event")).to_have_count(0)

    page.go_back()
    expect(page.get_by_text("Every piece is free for this trip.")).to_be_visible()
    page.get_by_role("button", name="Make it a booking").click()
    expect(page.get_by_text("It is booked. Its pieces are held from")).to_be_visible()
    page.get_by_role("link", name="Home").locator("visible=true").click()
    card = page.locator(".event")
    expect(card).to_have_count(1)
    expect(card).to_contain_text(office.customer.name)
    expect(card).to_contain_text("Nikah")
    expect(card).to_contain_text("In 7 days")
    expect(card).to_contain_text("6 pieces")


def test_avail_16_two_people_book_the_last_pieces_and_one_is_refused_in_clear_words(
    owners_page, new_context, sign_in, office, dish, typed_estimate
):
    first = owners_page
    colleague = MembershipFactory(branch=office.branch, role=Role.OFFICE_STAFF)
    context = new_context()
    sign_in(context, colleague.user)
    second = context.new_page()
    # Both have the form open, and both see enough of the ten.
    for page, pieces in ((first, 8), (second, 7)):
        page.goto(reverse("bookings:new_estimate", args=[uuid.uuid7()]))
        typed_estimate(page, pieces)
        expect(page.get_by_role("button", name="Book now")).to_be_enabled()

    first.get_by_role("button", name="Book now").click()
    expect(first.get_by_text("It is booked. Its pieces are held from")).to_be_visible()
    second.get_by_role("button", name="Book now").click()

    refused = second.get_by_role("alert")
    held_by = f"Held by {office.customer.name} (booking 1001)."
    expect(refused).to_contain_text(
        ["Not saved: some pieces are short.", f"Chafing dish: 5 short. {held_by}"]
    )
    # And beside the item itself.
    beside = second.locator("[id^=look-]")
    expect(beside).to_contain_text("Only 2 are free for this trip.")
    made = Booking.objects.for_business(office.business).for_branch(office.branch)
    assert [(one.number, one.status) for one in made] == [(1001, Status.BOOKED)]

    # Nothing that was typed is lost, so with fewer pieces it is booked with one more tap.
    second.get_by_role("textbox", name="Pieces of Chafing dish").fill("2")
    expect(beside).not_to_contain_text("short")
    second.get_by_role("button", name="Book now").click()
    expect(second.get_by_text("It is booked. Its pieces are held from")).to_be_visible()
    booked = made.filter(status=Status.BOOKED).order_by("number")
    assert [office.lines(one) for one in booked] == [{"Chafing dish": 8}, {"Chafing dish": 2}]
