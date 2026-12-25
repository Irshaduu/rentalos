"""The godown in a real browser (docs/rules/godown.md): a load is found on the timetable and marked
Out, with counts that are typed on a weak signal; a second trip; an undo; and a new time back."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.customers.tests.factories import CustomerFactory
from apps.godown.tests.conftest import Yard
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

DAY = timedelta(days=1)
FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
}


@pytest.fixture
def yard(owner):
    return Yard(branch=owner.branch)


@pytest.fixture
def godown_page(page, sign_in, yard):
    """A page with the Godown Manager signed in."""
    person = MembershipFactory(branch=yard.branch, role=Role.GODOWN_MANAGER)
    sign_in(page.context, person.user)
    return page


@pytest.fixture
def trip_of(yard):
    """A booking whose load leaves tonight, or on another day."""

    def make(name, pieces, *, starts=0, days=2, **more):
        tonight = timezone.localtime().replace(hour=23, minute=59, second=0, microsecond=0)
        leaves = tonight + starts * DAY
        made = min(leaves, timezone.now()) - DAY
        customer = CustomerFactory(business=yard.business, name=name)
        return yard.trip(pieces, leaves, leaves + days * DAY, now=made, customer=customer, **more)

    return make


def test_the_godown_marks_a_load_out_a_second_trip_and_undoes_a_wrong_tap(
    godown_page, yard, trip_of, send_twice
):
    page = godown_page
    dish = yard.item(20, name="Chafing dish")
    booking = trip_of("Pearl Events", {dish: 8})
    page.goto(reverse("godown:godown"))
    expect(page.get_by_role("heading", name="Godown")).to_be_visible()

    today = page.get_by_role("region", name="today")
    today.get_by_role("link", name="Pearl Events").click()
    page.get_by_role("link", name="Mark Out").click()
    box = page.get_by_role("dialog", name="Mark Out")
    expect(box.get_by_text("Did all 8 pieces in 1 item load?")).to_be_visible()
    sent = send_twice(page, box.get_by_role("button", name="Yes, everything loaded"))
    expect(page.get_by_text("It is Out, with 8 pieces.")).to_be_visible()
    assert len(sent) == 1
    assert len(yard.outs(booking)) == 1

    # The office adds two, and they are a second trip.
    yard.change(booking, now=None, pieces={dish.pk: Edit(8, 10)})
    page.goto(reverse("godown:godown"))
    today.get_by_role("link", name="Second trip").click()
    page.get_by_role("link", name="Mark Out").click()
    box.get_by_role("button", name="Yes, everything loaded").click()
    expect(page.get_by_text("The second trip is Out, with 2 pieces.")).to_be_visible()

    # Neither left: a wrong tap.
    page.wait_for_load_state()
    page.get_by_role("link", name="Undo Out").click()
    box = page.get_by_role("dialog", name="Undo this Out?")
    box.get_by_role("link", name="Keep it Out").click()
    expect(box).to_be_hidden()
    for said in ("The second trip waits again.", "It is Booked again."):
        page.wait_for_load_state()
        page.get_by_role("link", name="Undo Out").click()
        box.get_by_role("button", name="Undo Out").click()
        expect(page.get_by_text(said)).to_be_visible()
    assert yard.parts(booking) == {"Chafing dish": (10, 0)}


def test_counts_typed_in_the_godown_are_kept_when_the_signal_goes_and_enter_sends_only_them(
    godown_page, yard, trip_of
):
    page = godown_page
    booking = trip_of(
        "Pearl Events",
        {yard.item(20, name="Chafing dish"): 8},
        borrowed={uuid.uuid7(): FOUNTAIN},
    )
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Mark Out").click()
    box = page.get_by_role("dialog", name="Mark Out")
    everything = box.get_by_role("button", name="Yes, everything loaded")
    expect(everything).to_be_visible()

    box.get_by_text("Some lines loaded differently").click()
    # Now only the counts can be sent.
    expect(everything).to_be_hidden()
    dishes = box.get_by_role("textbox", name="Loaded, Chafing dish")
    dishes.fill("12")
    fountain = box.get_by_role("group", name="Loaded, Fountain")
    fountain.get_by_role("button", name="One less").click()
    page.context.set_offline(True)
    box.get_by_role("button", name="Mark Out with these counts").click()
    expect(box.locator("#not-sent")).to_be_visible()
    expect(dishes).to_have_value("12")
    page.context.set_offline(False)
    dishes.press("Enter")

    expect(page.get_by_text("It is Out, with 14 pieces.")).to_be_visible()
    assert yard.parts(booking) == {"Chafing dish": (12, 12), "Fountain": (2, 2)}


def test_a_line_that_did_not_load_goes_down_to_0_with_the_button(godown_page, yard, trip_of):
    page = godown_page
    dish, tray = yard.item(20, name="Chafing dish"), yard.item(20, name="Tray")
    booking = trip_of("Pearl Events", {dish: 8, tray: 2})
    page.goto(reverse("godown:mark_out", args=[booking.pk]))
    page.get_by_text("Some lines loaded differently").click()
    trays = page.get_by_role("textbox", name="Loaded, Tray")
    less = page.get_by_role("group", name="Loaded, Tray").get_by_role("button", name="One less")

    for left in ("1", "0", "0"):
        less.click()
        expect(trays).to_have_value(left)
    page.get_by_role("button", name="Mark Out with these counts").click()

    expect(page.get_by_text("It is Out, with 8 pieces.")).to_be_visible()
    assert yard.parts(booking) == {"Chafing dish": (8, 8), "Tray": (0, 0)}


def test_the_office_books_after_a_late_load_got_a_new_time_back(
    page, sign_in, yard, trip_of, listening
):
    office = MembershipFactory(branch=yard.branch, role=Role.OFFICE_STAFF)
    sign_in(page.context, office.user)
    dish = yard.item(10, name="Chafing dish")
    late = trip_of("Lotus", {dish: 8}, starts=-5)
    yard.leaves(late, now=late.loading_at)
    waits = trip_of("Pearl Events", {dish: 9}, starts=4, booked=False)
    page.goto(reverse("bookings:booking", args=[waits.pk]))
    expect(page.get_by_role("button", name="Make it a booking")).to_be_disabled()

    page.get_by_role("link", name="New time back").click()
    box = listening(page.get_by_role("dialog", name="New time back"))
    tomorrow = timezone.localtime() + DAY
    box.get_by_label("Back, expected").fill(f"{tomorrow:%Y-%m-%d}T09:30")
    box.get_by_role("button", name="Save").click()

    expect(page.get_by_text(f"Booking {late.number} is expected back on")).to_be_visible()
    page.get_by_role("button", name="Make it a booking").click()
    expect(page.get_by_text("It is booked.")).to_be_visible()
    assert yard.saved(waits).status == Status.BOOKED


def test_with_no_script_a_load_goes_out_with_its_counts_and_is_undone(plain_page, yard, trip_of):
    page = plain_page
    booking = trip_of("Pearl Events", {yard.item(20, name="Chafing dish"): 8})
    page.goto(reverse("godown:godown"))
    page.get_by_role("link", name="Pearl Events").first.click()

    page.get_by_role("link", name="Mark Out").click()
    page.get_by_text("Some lines loaded differently").click()
    page.get_by_role("textbox", name="Loaded, Chafing dish").fill("6")
    page.get_by_role("button", name="Mark Out with these counts").click()
    expect(page.get_by_text("It is Out, with 6 pieces.")).to_be_visible()
    page.get_by_role("link", name="New time back").click()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text(f"Booking {booking.number} is expected back on")).to_be_visible()
    page.get_by_role("link", name="Undo Out").click()
    page.get_by_role("button", name="Undo Out").click()
    expect(page.get_by_text("It is Booked again.")).to_be_visible()
    assert yard.parts(booking) == {"Chafing dish": (8, 0)}


COMES_TO_THE_FRONT = "document.dispatchEvent(new Event('visibilitychange'))"
TAPS_WHILE_IT_LOADS = """
addEventListener("beforeunload", () => {
  setTimeout(() => document.querySelector("#main .event a[hx-get]").click(), 300);
});
"""


def test_a_tap_in_the_morning_is_never_lost_to_the_page_that_loads_itself_again(
    godown_page, yard, trip_of
):
    """On a weak signal the event's box is still on its way when the server says that it answers."""
    page = godown_page
    page.clock.install(time=timezone.localtime().replace(hour=12, minute=0))
    trip_of("Pearl Events", {yard.item(20, name="Chafing dish"): 8})
    page.goto(reverse("home:home"))
    page.wait_for_load_state()
    page.clock.fast_forward("20:00:00")
    asked, tapped = [], []
    page.route("**/health/", lambda route: asked.append(route))
    page.route("**/events/**", lambda route: tapped.append(route))
    with page.expect_request("**/health/"):
        page.evaluate(COMES_TO_THE_FRONT)
    with page.expect_request("**/events/**"):
        page.locator("#main .event a[hx-get]").first.click()

    page.evaluate("window.isTheOldPage = true")
    with page.expect_response("**/health/"):
        asked.pop().continue_()
    # It would load itself again now.
    page.wait_for_timeout(500)
    tapped.pop().continue_()

    expect(page.get_by_role("dialog", name="Pearl Events")).to_be_visible()
    assert page.evaluate("window.isTheOldPage")


def test_a_tap_while_the_new_page_is_still_on_its_way_stops_it(godown_page, yard, trip_of):
    """The old page stands there until the new one comes, and its box would go with it."""
    page = godown_page
    page.clock.install(time=timezone.localtime().replace(hour=12, minute=0))
    trip_of("Pearl Events", {yard.item(20, name="Chafing dish"): 8})
    page.goto(reverse("home:home"))
    page.wait_for_load_state()
    page.evaluate("window.isTheOldPage = true")
    page.clock.fast_forward("20:00:00")
    # The new page never comes. The page taps by itself, because Playwright would wait for it.
    page.route(page.url, lambda route: None)
    page.evaluate(TAPS_WHILE_IT_LOADS)
    page.evaluate(COMES_TO_THE_FRONT)

    expect(page.get_by_role("dialog", name="Pearl Events")).to_be_visible()
    assert page.evaluate("window.isTheOldPage")


@pytest.mark.parametrize("address", ["godown:godown", "home:home"])
def test_a_page_left_open_over_the_night_is_loaded_again_in_the_morning(
    godown_page, yard, trip_of, address
):
    """It would call yesterday today. With no signal it stays as it is, and a box is left alone."""
    page = godown_page
    page.clock.install(time=timezone.localtime().replace(hour=12, minute=0))
    trip_of("Pearl Events", {yard.item(20, name="Chafing dish"): 8})
    page.goto(reverse(address))
    page.evaluate("window.isTheOldPage = true")

    # Looked at again on the same day.
    page.evaluate(COMES_TO_THE_FRONT)
    page.clock.fast_forward("20:00:00")
    page.context.set_offline(True)
    page.evaluate(COMES_TO_THE_FRONT)
    page.evaluate("document.getElementById('box').showModal()")
    page.context.set_offline(False)
    page.evaluate(COMES_TO_THE_FRONT)
    page.wait_for_load_state("networkidle")
    assert page.evaluate("window.isTheOldPage")

    page.evaluate("document.getElementById('box').close()")
    with page.expect_navigation():
        page.evaluate(COMES_TO_THE_FRONT)

    assert not page.evaluate("window.isTheOldPage")
    expect(page.locator("#main").get_by_text("Pearl Events").first).to_be_visible()
