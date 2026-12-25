"""A second trip in a real browser (docs/rules/godown.md, GODOWN-11): the office adds pieces to a
booking that is Out, on its Edit page, and the godown marks them Out. The rules of that page:
apps/bookings/tests/test_edit_when_out.py."""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.models import Status
from apps.bookings.tests.factories import move_to
from apps.customers.tests.factories import CustomerFactory
from apps.godown.tests.conftest import Yard
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

DAY = timedelta(days=1)
SAVED = "Saved. What changed is kept under Changes."


@pytest.fixture
def yard(owner):
    return Yard(branch=owner.branch)


@pytest.fixture
def dish(yard):
    return yard.item(10, name="Chafing dish", rent=Decimal("180.00"))


@pytest.fixture
def left(yard, dish):
    """A booking of 4 dishes and a borrowed fountain that left an hour ago, back in 2 days."""
    now = timezone.now()
    customer = CustomerFactory(business=yard.business, name="Pearl Events")
    fountain = {
        "name": "Fountain",
        "lender": "Another event group",
        "pieces": 1,
        "rent": Decimal("2500.00"),
    }
    booking = yard.trip(
        {dish: 4},
        now - timedelta(hours=1),
        now + 2 * DAY,
        now=now - DAY,
        customer=customer,
        borrowed={uuid.uuid7(): fountain},
    )
    yard.leaves(booking, now=now - timedelta(hours=1))
    return booking


@pytest.fixture
def page_of(yard, new_context, sign_in):
    """A page of a browser of its own, with a person of this role signed in."""

    def open_page(role):
        person = MembershipFactory(branch=yard.branch, role=role)
        context = new_context()
        sign_in(context, person.user)
        return context.new_page()

    return open_page


def pieces_of(page, name):
    return page.get_by_role("textbox", name=f"Pieces of {name}")


def add_item(page, name, pieces):
    page.get_by_label("Add an item").fill(name)
    page.locator("#found-items").get_by_role("button", name=re.compile(name)).click()
    expect(pieces_of(page, name)).to_be_focused()
    page.keyboard.type(str(pieces))


def test_a_second_trip_from_the_office_to_the_truck(page_of, yard, dish, left, listening):
    office, godown = page_of(Role.OFFICE_STAFF), page_of(Role.GODOWN_MANAGER)
    yard.item(20, name="Tray", rent=Decimal("40.00"))
    booking = reverse("bookings:booking", args=[left.pk])
    office.goto(booking)
    office.get_by_role("link", name="Edit").click()
    form = listening(office.locator("#estimate"))
    expect(form.get_by_text("It is Out, so its customer")).to_be_visible()

    # One less stops at the pieces that left.
    dishes = form.get_by_role("group", name="Pieces of Chafing dish")
    dishes.get_by_role("button", name="One less").click()
    expect(pieces_of(form, "Chafing dish")).to_have_value("4")
    for pieces in ("5", "6"):
        dishes.get_by_role("button", name="One more").click()
        expect(pieces_of(form, "Chafing dish")).to_have_value(pieces)
    expect(form.get_by_text("4 Out, 6 available for a second trip, ₹1,080")).to_be_visible()
    add_item(office, "Tray", 3)
    expect(office.locator("#estimate-total")).to_contain_text("₹3,700")
    office.get_by_role("button", name="Save the changes").click()
    expect(office.get_by_text(SAVED)).to_be_visible()
    # The answer, and what every role reads on the page while they wait.
    expect(office.get_by_text("5 pieces wait for a second trip.")).to_have_count(2)

    # The trays are taken off before it leaves.
    office.wait_for_load_state()
    office.get_by_role("link", name="Edit").click()
    listening(office.locator("#estimate"))
    pieces_of(office, "Tray").fill("0")
    expect(office.get_by_text("0 pieces: it is taken off.")).to_be_visible()

    # The godown has its Mark Out open meanwhile, for the load as it was.
    godown.goto(booking)
    expect(godown.get_by_text("5 pieces wait for a second trip.")).to_be_visible()
    godown.get_by_role("link", name="Mark Out").click()
    box = godown.get_by_role("dialog", name="Mark Out")
    everything = box.get_by_role("button", name="Yes, everything loaded")
    expect(everything).to_be_visible()
    office.get_by_role("button", name="Save the changes").click()
    expect(office.get_by_text("2 pieces wait for a second trip.")).to_have_count(2)
    everything.click()
    expect(box.get_by_text("The booking was changed meanwhile")).to_be_visible()
    everything.click()
    expect(godown.get_by_text("The second trip is Out, with 2 pieces.")).to_be_visible()

    assert yard.parts(left) == {"Chafing dish": (6, 6), "Tray": (0, 0), "Fountain": (1, 1)}
    yard.assert_everything_agrees(now=timezone.now())
    office.goto(reverse("bookings:edit", args=[left.pk]))
    expect(office.get_by_text("6 Out, 4 available for a second trip")).to_be_visible()


def test_a_load_that_leaves_while_its_booking_is_changed(page_of, yard, dish, listening, watching):
    """The form of a booking that is Booked becomes the one of now, with what was typed."""
    page = page_of(Role.OFFICE_STAFF)
    until_quiet = watching(page)
    now = timezone.now()
    booking = yard.trip({dish: 4}, now + timedelta(hours=1), now + 2 * DAY, now=now - DAY)
    page.goto(reverse("bookings:edit", args=[booking.pk]))
    form = listening(page.locator("#estimate"))
    pieces_of(form, "Chafing dish").fill("6")
    form.get_by_label("Site manager").fill("Ravi")
    form.get_by_label("Event date").fill(f"{timezone.localdate() + 9 * DAY:%Y-%m-%d}")
    expect(form.locator("#times-line")).to_contain_text("Loading")
    until_quiet()
    yard.leaves(booking, now=now)

    page.get_by_role("button", name="Save the changes").click()

    said = page.get_by_text("It is Out now, so this cannot be changed.")
    expect(said).to_be_in_viewport()
    expect(
        page.get_by_text("Not kept, because it cannot change any more: Event date")
    ).to_be_visible()
    expect(page.get_by_label("Site manager")).to_have_value("Ravi")
    expect(page.get_by_label("Event date")).to_have_count(0)
    # The form of now asks and answers like the one before.
    form = listening(page.locator("#estimate"))
    expect(pieces_of(form, "Chafing dish")).to_have_value("6")
    pieces_of(form, "Chafing dish").fill("11")
    expect(form.get_by_text("1 short.")).to_be_visible()
    pieces_of(form, "Chafing dish").fill("7")
    expect(form.get_by_text("1 short.")).to_be_hidden()
    page.get_by_role("button", name="Save the changes").click()

    expect(page.get_by_text("3 pieces wait for a second trip.")).to_have_count(2)
    assert yard.parts(booking) == {"Chafing dish": (7, 4)}
    assert yard.saved(booking).site_manager == "Ravi"


def test_another_borrowed_item_while_the_cost_of_the_first_is_not_known(
    page_of, yard, left, listening
):
    page = page_of(Role.OFFICE_STAFF)
    page.goto(reverse("bookings:edit", args=[left.pk]))
    listening(page.locator("#estimate"))
    page.get_by_role("button", name="Add a borrowed item").click()

    expect(page.get_by_label("Borrowed item", exact=True)).to_be_focused()
    page.keyboard.type("Arch")
    page.get_by_label("Whose it is").fill("Sample Group")
    page.get_by_label("Rent for one piece").fill("700")
    # The one that left has only its cost.
    page.get_by_label("Cost to us for one, if known").first.fill("1500")
    page.get_by_role("button", name="Save the changes").click()

    expect(page.get_by_text("1 piece waits for a second trip.")).to_have_count(2)
    assert yard.parts(left) == {"Chafing dish": (4, 4), "Fountain": (1, 1), "Arch": (1, 0)}


def test_with_no_script_a_booking_that_is_out_gets_more_pieces_and_a_new_time_back(
    plain_page, yard, dish, left
):
    page = plain_page
    page.goto(reverse("bookings:booking", args=[left.pk]))
    page.get_by_role("link", name="Edit").click()
    pieces_of(page, "Chafing dish").fill("3")
    page.get_by_label("Back, expected").fill(f"{timezone.localdate() + 4 * DAY:%Y-%m-%d}T09:30")
    page.get_by_role("button", name="Save the changes").click()
    expect(page.get_by_text("4 left the godown already, so it cannot be less.")).to_be_visible()

    pieces_of(page, "Chafing dish").fill("6")
    page.get_by_role("button", name="Save the changes").click()
    # The answer, and what waits under it.
    expect(page.get_by_text("2 pieces wait for a second trip.")).to_have_count(2)
    back = timezone.localtime(yard.saved(left).back_at)
    assert (back.date(), back.hour) == (timezone.localdate() + 4 * DAY, 9)


def test_the_save_bar_has_no_empty_line_when_there_is_no_total(page_of, left):
    move_to(left, Status.BACK, timezone.now())
    page = page_of(Role.OFFICE_STAFF)
    page.goto(reverse("bookings:edit", args=[left.pk]))
    bar = page.locator(".actionbar")
    save = bar.get_by_role("button", name="Save the changes")

    page.set_viewport_size({"width": 375, "height": 812})
    outer, inner = bar.bounding_box(), save.bounding_box()
    above = inner["y"] - outer["y"]
    below = outer["y"] + outer["height"] - inner["y"] - inner["height"]
    assert above == pytest.approx(below, abs=1)

    # On a laptop the button still stands on the right.
    page.set_viewport_size({"width": 1280, "height": 720})
    outer, inner = bar.bounding_box(), save.bounding_box()
    before = inner["x"] - outer["x"]
    after = outer["x"] + outer["width"] - inner["x"] - inner["width"]
    assert after < 40 < before
