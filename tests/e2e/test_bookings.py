"""The bookings in a real browser (docs/rules/bookings.md): the office finds an estimate, calls
again, books it, is refused when the pieces are gone, and cancels; the godown adds a map link."""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings import selectors
from apps.bookings.models import FollowUp, Status
from apps.core.days import month_away
from apps.customers.tests.factories import CustomerFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

DAY = timedelta(days=1)


@pytest.fixture
def estimate_for(office):
    """An estimate of a trip in a week, whose first call was due yesterday."""

    def make(name, pieces):
        now = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0)
        customer = CustomerFactory(business=office.business, name=name)
        leaves = now + 7 * DAY
        return office.trip(
            pieces, leaves, leaves + 2 * DAY, booked=False, now=now - 3 * DAY, customer=customer
        )

    return make


def test_the_office_calls_again_books_and_is_told_who_has_the_pieces(
    owners_page, office, estimate_for, send_twice
):
    page = owners_page
    dish = office.item(10, name="Chafing dish")
    pearl, lotus = estimate_for("Pearl Events", {dish: 8}), estimate_for("Lotus", {dish: 5})
    page.goto(reverse("bookings:bookings"))
    calls = page.get_by_role("region", name="To call")
    expect(calls.get_by_role("link")).to_have_count(2)
    expect(calls.get_by_role("link", name="Pearl Events")).to_contain_text("1 day late")

    # The search as it is typed: the calls go, and the chips count what is found.
    search = page.get_by_role("searchbox")
    search.press_sequentially("lotus")
    rows = page.locator(".ledger__row")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Lotus")
    expect(page.get_by_role("link", name="Estimates 1")).to_be_visible()
    expect(search).to_be_focused()
    page.get_by_role("link", name="Clear the search").click()
    expect(calls).to_be_visible()

    # A call, with two more taps while the first is on its way.
    calls.get_by_role("link", name="Pearl Events").click()
    expect(page.get_by_text("Every piece is free for this trip.")).to_be_visible()
    page.get_by_role("link", name="Call again later").click()
    box = page.get_by_role("dialog", name="Call again later")
    box.get_by_text("In 3 days", exact=True).click()
    box.get_by_label("What they said").fill("Asks his brother")
    sent = send_twice(page, box.get_by_role("button", name="Save"))
    expect(page.get_by_text("Saved. Call again on")).to_be_visible()
    expect(page.get_by_text("They said: Asks his brother")).to_be_visible()
    assert len(sent) == 1
    follow_ups = FollowUp.objects.for_business(office.business).for_branch(office.branch)
    assert follow_ups.filter(booking=pearl).count() == 2

    # Two people have the last pieces on their screens. The second one is told who has them.
    second = page.context.new_page()
    second.goto(reverse("bookings:booking", args=[lotus.pk]))
    expect(second.get_by_text("Every piece is free for this trip.")).to_be_visible()
    sent = send_twice(page, page.get_by_role("button", name="Make it a booking"))
    expect(page.get_by_text("It is booked. Its pieces are held from")).to_be_visible()
    assert len(sent) == 1
    second.get_by_role("button", name="Make it a booking").click()
    expect(second.get_by_text("It was not booked: some pieces are short.")).to_be_visible()
    expect(second.get_by_text("3 pieces short")).to_be_visible()
    expect(second.get_by_role("button", name="Make it a booking")).to_be_disabled()
    assert office.saved(lotus).status == Status.ESTIMATE
    second.get_by_role("link", name=f"Pearl Events, booking {pearl.number}").click()
    expect(second.get_by_role("heading", name="Pearl Events")).to_be_visible()

    # Cancelled, always with why. Its pieces are free for the other one.
    second.get_by_role("link", name="Cancel this booking").click()
    box = second.get_by_role("dialog", name="Cancel this booking")
    box.get_by_text("They chose another company", exact=True).click()
    box.get_by_role("button", name="Cancel this booking").click()
    expect(second.get_by_text("Cancelled. It is kept, with why.")).to_be_visible()
    page.goto(reverse("bookings:booking", args=[lotus.pk]))
    page.get_by_role("button", name="Make it a booking").click()
    expect(page.get_by_text("It is booked. Its pieces are held from")).to_be_visible()


def test_of_two_days_for_the_next_call_the_last_one_picked_is_saved(
    owners_page, office, estimate_for
):
    page = owners_page
    booking = estimate_for("Pearl Events", {office.item(10): 1})
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Call again later").click()
    box = page.get_by_role("dialog", name="Call again later")
    typed_day = box.get_by_label("Or pick a day")
    picked = box.locator("[type=radio]:checked")
    today = timezone.localdate()
    expect(picked).to_have_count(1)

    # A day is typed, and then the first usual one is tapped after all.
    typed_day.fill(f"{today + 5 * DAY:%Y-%m-%d}")
    expect(picked).to_have_count(0)
    box.get_by_text("In 3 days", exact=True).click()
    expect(typed_day).to_have_value("")
    typed_day.fill(f"{today + 5 * DAY:%Y-%m-%d}")
    box.get_by_text("Tomorrow", exact=True).click()
    expect(typed_day).to_have_value("")
    # Or the browser itself stops the form.
    assert typed_day.evaluate("day => day.checkValidity()")
    box.get_by_role("button", name="Save").click()

    expect(page.get_by_text("Saved. Call again on")).to_be_visible()
    follow_ups = FollowUp.objects.for_business(office.business).for_branch(office.branch)
    assert follow_ups.get(booking=booking, done_at=None).call_on == today + DAY


def test_the_godown_manager_adds_a_map_link_and_sees_no_money(page, sign_in, office, estimate_for):
    person = MembershipFactory(branch=office.branch, role=Role.GODOWN_MANAGER)
    sign_in(page.context, person.user)
    booking = estimate_for("Pearl Events", {office.item(10, name="Chafing dish"): 8})
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    expect(page.get_by_role("heading", name="Pearl Events")).to_be_visible()
    expect(page.get_by_text("₹")).to_have_count(0)

    page.get_by_role("link", name="Add a map link").click()
    box = page.get_by_role("dialog", name="Add a map link")
    box.get_by_label("Google Maps link").fill("Sample Hall")
    box.get_by_role("button", name="Save the link").click()
    expect(box.locator(".field__error")).to_contain_text("Paste a Google Maps link")
    link = "https://maps.app.goo.gl/sample"
    box.get_by_label("Google Maps link").fill(f"Sample Hall {link}")
    box.get_by_role("button", name="Save the link").click()

    expect(page.get_by_text("has this map link now.")).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("^Map"))).to_have_attribute("href", link)


def test_with_no_script_a_booking_is_called_about_booked_and_cancelled(
    plain_page, office, estimate_for
):
    page = plain_page
    booking = estimate_for("Pearl Events", {office.item(10): 8})
    page.goto(reverse("bookings:bookings"))
    page.get_by_role("region", name="To call").get_by_role("link").click()

    page.get_by_role("link", name="Call again later").click()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved. Call again on")).to_be_visible()
    page.get_by_role("button", name="Make it a booking").click()
    expect(page.get_by_text("It is booked.")).to_be_visible()
    page.get_by_role("link", name="Cancel this booking").click()
    page.get_by_text("Typed by mistake", exact=True).click()
    page.get_by_role("button", name="Cancel this booking").click()
    expect(page.get_by_text("Cancelled. It is kept, with why.")).to_be_visible()
    assert office.saved(booking).status == Status.CANCELLED


def test_book_26_the_older_ones_come_under_the_others_and_the_way_back_keeps_them(
    owners_page, office, monkeypatch
):
    monkeypatch.setattr(selectors, "PART", 1)
    page = owners_page
    dish = office.item(10, name="Chafing dish")
    # Each event in a month of its own, whatever day it is today.
    for name, months in (("Tulip Events", 2), ("Lotus Events", 3), ("Pearl Events", 4)):
        booking = office.booked(
            {dish: 1},
            first_day=month_away(timezone.localdate(), months),
            now=timezone.now(),
            customer=CustomerFactory(business=office.business, name=name),
        )
        office.cancel(booking, now=timezone.now())
    page.goto(f"{reverse('bookings:bookings')}?show=cancelled")
    rows = page.locator(".ledger__row")
    expect(rows).to_have_count(1)
    older = page.get_by_role("link", name="2 more before")
    before = older.bounding_box()["y"]

    older.click()

    # The next card stands where the button stood, and the page did not move.
    expect(rows).to_have_count(2)
    expect(page.get_by_role("link", name="1 more before")).to_be_visible()
    assert abs(page.locator(".ledger").nth(1).bounding_box()["y"] - before) < 5
    rows.filter(has_text="Lotus Events").click()
    expect(page.get_by_role("heading", name="Lotus Events", level=1)).to_be_visible()
    page.go_back()
    expect(rows).to_have_count(2)
