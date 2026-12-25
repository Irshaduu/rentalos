"""The return check in a real browser (docs/rules/godown.md): the load is counted on a phone with a
weak signal, and nothing typed is lost; then what was missing comes back, and what was borrowed goes
back to its owner."""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.customers.tests.factories import CustomerFactory
from apps.godown.selectors import price_of_borrowed
from apps.godown.tests.conftest import Yard
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
}
#: Everything that a page keeps on this device.
KEPT = "Object.entries(localStorage).filter(([name]) => name.startsWith('draft:'))"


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
def dish(yard):
    return yard.item(20, name="Chafing dish", purchase_price=Decimal(3200))


@pytest.fixture
def load(yard, dish):
    """A load that left yesterday: 8 dishes, 40 trays and 3 borrowed fountains."""
    now = timezone.now()
    booking = yard.trip(
        {dish: 8, yard.item(50, name="Tray"): 40},
        now - timedelta(days=1),
        now + timedelta(days=1),
        now=now - timedelta(days=2),
        customer=CustomerFactory(business=yard.business, name="Pearl Events"),
        borrowed={uuid.uuid7(): FOUNTAIN},
    )
    yard.leaves(booking, now=now - timedelta(days=1))
    return booking


def line_of(page, name):
    return page.get_by_role("group", name=name, exact=True)


def marks(words, name):
    """The name of a link that marks one item, as a screen reader says it. A browser can put a space
    before the comma, because the item's name is hidden from the eye."""
    return re.compile(rf"^{words} ?, {name}$")


def tap(line, words):
    line.get_by_role("radio", name=words, exact=True).check()


def back_and_broken(line, name):
    words = ("Came back", "Of those, broken")
    return [line.get_by_role("textbox", name=f"{word}, {name}") for word in words]


def count_all(page):
    for name, words in (
        ("Chafing dish", "All 8 back"),
        ("Tray", "All 40 back"),
        ("Fountain", "All 3 back"),
    ):
        tap(line_of(page, name), words)


def open_count(page, booking):
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Start the return check").click()
    expect(page.get_by_role("heading", name="Return check")).to_be_visible()


def test_the_godown_counts_a_load_and_what_was_missing_comes_back(
    godown_page, yard, load, send_twice
):
    page = godown_page
    open_count(page, load)
    save = page.get_by_role("button", name="Save the count")
    expect(page.get_by_text("0 of 3 lines counted")).to_be_visible()
    expect(save).to_be_disabled()

    tap(line_of(page, "Tray"), "All 40 back")
    tap(line_of(page, "Fountain"), "All 3 back")
    dishes = line_of(page, "Chafing dish")
    came_back, broken = back_and_broken(dishes, "Chafing dish")
    expect(came_back).to_be_hidden()
    tap(dishes, "Not all, or broken")
    expect(page.get_by_text("2 of 3 lines counted")).to_be_visible()
    # Nothing is filled in, and one tap less than 1 is the answer 0.
    expect(came_back).to_have_value("")
    came_back.fill("6")
    expect(dishes.locator("[data-missing]")).to_be_visible()
    # Also for who cannot see it: said from a part that was there before.
    expect(dishes.get_by_role("status")).to_have_text("2 missing")
    expect(save).to_be_disabled()
    how_many_broken = dishes.get_by_role("group", name="Of those, broken")
    how_many_broken.get_by_role("button", name="One less").click()
    expect(broken).to_have_value("0")
    expect(page.get_by_text("3 of 3 lines counted")).to_be_visible()
    sent = send_twice(page, save)

    expect(page.get_by_text("Counted: 2 missing.")).to_be_visible()
    assert len(sent) == 1
    assert yard.gone(load) == {("Chafing dish", "missing"): 2}
    # Counted and saved, so the device keeps nothing of it.
    assert page.evaluate(KEPT) == []

    page.wait_for_load_state()
    gone = page.get_by_role("region", name="Missing and broken")
    gone.get_by_role("link", name=marks("Came back", "Chafing dish")).click()
    box = page.get_by_role("dialog", name="Came back")
    whole = box.get_by_role("group", name="Came back whole")
    whole.get_by_role("button", name="One more").click()
    box.get_by_role("group", name="Came back broken").get_by_role("button", name="One more").click()
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved: 1 came back whole, and 1 broken.")).to_be_visible()
    assert yard.gone(load) == {("Chafing dish", "broken"): 1}

    # A wrong tap.
    page.wait_for_load_state()
    gone.get_by_role("link", name=marks("Undo", "Chafing dish")).click()
    box = page.get_by_role("dialog", name="Undo this?")
    box.get_by_role("button", name="Undo").click()
    expect(page.get_by_text("Undone. They are missing again.")).to_be_visible()
    assert yard.gone(load) == {("Chafing dish", "missing"): 2}

    page.wait_for_load_state()
    borrowed = page.get_by_role("region", name="Borrowed items to give back")
    borrowed.get_by_role("link", name="Given back").click()
    box = page.get_by_role("dialog", name="Given back")
    box.get_by_role("button", name="One less").click()
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved: 2 pieces went back to their owner.")).to_be_visible()
    page.goto(reverse("godown:godown"))
    waits = page.get_by_role("region", name="Borrowed items to give back")
    expect(waits.get_by_text("1 to give back")).to_be_visible()
    yard.assert_everything_agrees(timezone.now())


def test_dishes_that_look_alike_are_told_apart_by_a_big_photo(godown_page, load):
    """The one who counts stands with the dish in one hand (docs/DESIGN.md, big photos)."""
    page = godown_page
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(reverse("godown:return_check", args=[load.pk]))

    for name in ("Chafing dish", "Fountain"):
        photo = line_of(page, name).locator(".tile").bounding_box()
        assert (photo["width"], photo["height"]) == (72, 72), name


def test_godown_13_the_page_names_the_line_that_is_left_and_leads_to_it(small_phone, load):
    """9 of 10 came back, none is broken, and the second box stays empty: the line looks counted."""
    page = small_phone
    open_count(page, load)
    dishes = line_of(page, "Chafing dish")
    asks = dishes.get_by_text("How many of those are broken? Type 0 if none is.")
    left = page.get_by_role("link", name="Next:")
    expect(left).to_have_text("Next: Chafing dish")
    tap(dishes, "Not all, or broken")
    came_back, broken = back_and_broken(dishes, "Chafing dish")
    expect(asks).to_be_hidden()
    came_back.fill("7")
    expect(asks).to_be_visible()
    tap(line_of(page, "Tray"), "All 40 back")
    tap(line_of(page, "Fountain"), "All 3 back")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    expect(broken).not_to_be_in_viewport()

    left.click()

    expect(broken).to_be_in_viewport()
    expect(broken).to_be_focused()
    page.keyboard.type("0")
    expect(asks).to_be_hidden()
    expect(left).to_be_hidden()
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Counted: 1 missing.")).to_be_visible()


@pytest.mark.parametrize(
    ("height", "is_named"), [(812, True), (460, False)], ids=["a phone", "a very small one"]
)
def test_godown_13_the_box_that_is_left_stands_between_the_bars(
    godown_page, load, height, is_named
):
    """The browser's own jump would put it behind a bar, or its item. Where the whole card has no
    room, the box itself counts."""
    page = godown_page
    page.set_viewport_size({"width": 375 if is_named else 320, "height": height})
    open_count(page, load)
    dishes = line_of(page, "Chafing dish")
    tap(dishes, "Not all, or broken")
    came_back, broken = back_and_broken(dishes, "Chafing dish")
    came_back.fill("7")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    page.get_by_role("link", name="Next:").click()

    expect(broken).to_be_focused()
    bars = [page.locator(bar).bounding_box() for bar in (".topbar", ".actionbar")]
    seen = [broken, dishes.locator(".count__name")] if is_named else [broken]
    for part in seen:
        place = part.bounding_box()
        assert place["y"] >= bars[0]["y"] + bars[0]["height"]
        assert place["y"] + place["height"] <= bars[1]["y"]


def test_godown_14_nothing_counted_is_lost_when_the_signal_goes_or_the_page_closes(
    godown_page, yard, load
):
    page = godown_page
    open_count(page, load)
    tap(line_of(page, "Tray"), "All 40 back")
    dishes = line_of(page, "Chafing dish")
    tap(dishes, "Not all, or broken")
    came_back, broken = back_and_broken(dishes, "Chafing dish")
    came_back.fill("7")
    broken.fill("1")

    # The signal goes in the middle, and the counting goes on.
    page.context.set_offline(True)
    tap(line_of(page, "Fountain"), "All 3 back")
    page.get_by_role("button", name="Save the count").click()
    expect(page.locator("#not-sent")).to_be_visible()
    expect(page.locator("#not-sent")).to_contain_text("What you typed is still here.")
    assert yard.saved(load).status == Status.OUT

    # The phone closes the page. What it kept has no name and no amount in it.
    ((name, kept),) = page.evaluate(KEPT)
    assert name == f"draft:return-check-{load.pk}"
    assert "Pearl" not in kept
    assert "Chafing" not in kept
    context = page.context
    context.set_offline(False)
    page.close()
    page = context.new_page()
    open_count(page, load)

    expect(page.get_by_text("3 of 3 lines counted")).to_be_visible()
    came_back, broken = back_and_broken(line_of(page, "Chafing dish"), "Chafing dish")
    expect(came_back).to_have_value("7")
    expect(broken).to_have_value("1")
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Counted: 1 missing, 1 broken.")).to_be_visible()
    assert page.evaluate(KEPT) == []

    # Counted again, it starts empty.
    page.wait_for_load_state()
    page.get_by_role("link", name="Count again").click()
    expect(page.get_by_text("0 of 3 lines counted")).to_be_visible()


def test_godown_14_when_the_answer_gets_lost_the_next_tap_saves_nothing_twice(
    godown_page, yard, load
):
    page = godown_page
    open_count(page, load)
    count_all(page)
    save = page.get_by_role("button", name="Save the count")

    def lose_the_answer(route):
        if route.request.method == "POST":
            route.fetch()
            route.abort()
        else:
            route.fallback()

    page.route("**/return-check/**", lose_the_answer)
    save.click()
    expect(page.locator("#not-sent")).to_be_visible()
    assert yard.saved(load).status == Status.BACK
    # The counts are still here, and on the device.
    expect(page.get_by_text("3 of 3 lines counted")).to_be_visible()
    assert len(page.evaluate(KEPT)) == 1

    page.unroute("**/return-check/**", lose_the_answer)
    save.click()
    # Here the browser may have the notice of the lost answer too.
    expect(page.get_by_text("Counted. Everything came back.").first).to_be_visible()
    assert not yard.last_check(load).is_again
    assert page.evaluate(KEPT) == []


def test_godown_14_a_line_that_changed_meanwhile_is_open_again_and_the_others_are_kept(
    godown_page, yard, load, dish
):
    page = godown_page
    open_count(page, load)
    tap(line_of(page, "Chafing dish"), "All 8 back")
    tap(line_of(page, "Tray"), "All 40 back")
    page.goto(reverse("godown:godown"))
    yard.change(load, now=None, pieces={dish.pk: Edit(8, 10)})
    yard.leaves(load, now=None)

    # On the page that opens again.
    open_count(page, load)
    expect(page.get_by_text("1 of 3 lines counted")).to_be_visible()
    tap(line_of(page, "Chafing dish"), "All 10 back")
    tap(line_of(page, "Fountain"), "All 3 back")
    # And on a page that is still open.
    yard.change(load, now=None, pieces={dish.pk: Edit(10, 11)})
    yard.leaves(load, now=None)
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("What went out changed meanwhile.")).to_be_visible()
    expect(page.get_by_text("2 of 3 lines counted")).to_be_visible()
    tap(line_of(page, "Chafing dish"), "All 11 back")
    page.get_by_role("button", name="Save the count").click()

    expect(page.get_by_text("Counted. Everything came back.")).to_be_visible()


def test_godown_12_what_was_typed_for_a_load_that_never_left_fills_nothing(godown_page, yard, load):
    page = godown_page
    open_count(page, load)
    count_all(page)
    page.goto(reverse("godown:godown"))
    yard.undo(load, now=None)
    yard.leaves(load, now=None)

    open_count(page, load)

    expect(page.get_by_text("0 of 3 lines counted")).to_be_visible()
    expect(page.get_by_role("button", name="Save the count")).to_be_disabled()


def test_godown_14_the_counts_are_there_again_for_a_person_who_was_signed_out(
    page, sign_in, yard, load
):
    person = MembershipFactory(branch=yard.branch, role=Role.GODOWN_MANAGER)
    sign_in(page.context, person.user)
    open_count(page, load)
    count_all(page)
    page.context.clear_cookies(name=settings.SESSION_COOKIE_NAME)

    page.get_by_role("button", name="Save the count").click()

    expect(page.get_by_text("your last change was not saved")).to_be_visible()
    sign_in(page.context, person.user)
    open_count(page, load)
    expect(page.get_by_text("3 of 3 lines counted")).to_be_visible()
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Counted. Everything came back.")).to_be_visible()
    assert page.evaluate(KEPT) == []


@pytest.fixture
def small_phone(godown_page):
    """So Save at the end of the count stands far below its top."""
    godown_page.set_viewport_size({"width": 375, "height": 500})
    return godown_page


def test_godown_17_a_count_of_somebody_else_is_never_replaced_unseen(small_phone, yard, load):
    page = small_phone
    open_count(page, load)
    count_all(page)
    yard.counted(load, {"Tray": (38, 0)}, now=None)
    save = page.get_by_role("button", name="Save the count")

    save.click()

    expect(page.get_by_text("counted it meanwhile")).to_be_in_viewport()
    assert yard.gone(load) == {("Tray", "missing"): 2}
    save.click()
    expect(page.get_by_text("Counted. Everything came back.")).to_be_visible()
    assert yard.gone(load) == {}


def test_borrow_4_why_a_new_count_is_refused_is_brought_into_view(small_phone, yard, load):
    page = small_phone
    yard.counted(load, now=None)
    yard.give_back(load, "Fountain", 3, now=None)
    page.goto(reverse("godown:return_check", args=[load.pk]))
    tap(line_of(page, "Chafing dish"), "All 8 back")
    tap(line_of(page, "Tray"), "All 40 back")
    tap(line_of(page, "Fountain"), "Not all, or broken")
    for box, pieces in zip(
        back_and_broken(line_of(page, "Fountain"), "Fountain"), ("1", "0"), strict=True
    ):
        box.fill(pieces)

    page.get_by_role("button", name="Save the count").click()

    expect(page.get_by_text("3 went back to their owner already")).to_be_in_viewport()


def test_a_wrong_number_comes_back_under_the_thumb_with_all_that_was_typed(godown_page, yard, load):
    page = godown_page
    open_count(page, load)
    tap(line_of(page, "Tray"), "All 40 back")
    tap(line_of(page, "Fountain"), "All 3 back")
    dishes = line_of(page, "Chafing dish")
    tap(dishes, "Not all, or broken")
    came_back, broken = back_and_broken(dishes, "Chafing dish")
    came_back.fill("9")
    broken.fill("0")
    page.get_by_role("button", name="Save the count").click()

    expect(dishes.get_by_text("Only 8 went out.")).to_be_in_viewport()
    expect(page.get_by_text("3 of 3 lines counted")).to_be_visible()
    dishes.get_by_role("group", name="Came back").get_by_role("button", name="One less").click()
    page.get_by_role("button", name="Save the count").click()
    expect(page.get_by_text("Counted. Everything came back.")).to_be_visible()
    assert yard.saved(load).status == Status.BACK


def test_the_owner_types_what_a_borrowed_piece_costs(owners_page, yard, load):
    page = owners_page
    yard.counted(load, {"Fountain": (2, 0)}, now=None)
    page.goto(reverse("bookings:booking", args=[load.pk]))
    page.get_by_role("link", name="Type what one costs").click()
    box = page.get_by_role("dialog", name="Price of a borrowed piece")
    box.get_by_label("What one piece costs").fill("9000")
    box.get_by_role("button", name="Save").click()

    expect(page.get_by_text("Saved. One Fountain costs ₹9,000.")).to_be_visible()
    gone = page.get_by_role("region", name="Missing and broken")
    expect(gone.get_by_text("₹9,000")).to_be_visible()
    fountain = yard.borrowed(load, "Fountain")
    assert price_of_borrowed(*yard.place, fountain) == 9000


def test_with_no_script_a_load_is_counted_and_a_line_that_is_not_is_named(plain_page, yard, load):
    page = plain_page
    page.goto(reverse("godown:return_check", args=[load.pk]))
    tap(line_of(page, "Tray"), "All 40 back")
    tap(line_of(page, "Fountain"), "Not all, or broken")
    for box, pieces in zip(
        back_and_broken(line_of(page, "Fountain"), "Fountain"), ("3", "1"), strict=True
    ):
        box.fill(pieces)
    save = page.get_by_role("button", name="Save the count")
    save.click()
    expect(line_of(page, "Chafing dish").get_by_text("Count this line.")).to_be_visible()

    tap(line_of(page, "Chafing dish"), "All 8 back")
    save.click()
    expect(page.get_by_text("Counted: 1 broken.")).to_be_visible()
    assert yard.gone(load) == {("Fountain", "broken"): 1}
    page.get_by_role("link", name="Given back").click()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved: 2 pieces went back to their owner.")).to_be_visible()
    page.get_by_role("link", name="Undo").click()
    page.get_by_role("button", name="Undo").click()
    expect(page.get_by_text("Undone. Their owner still waits for them.")).to_be_visible()
