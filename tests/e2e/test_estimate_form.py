"""New estimate and Edit in a real browser (docs/rules/bookings.md, BOOK-3 to BOOK-19): what the
scripts and htmx do there. The rules themselves: apps/bookings/tests/test_estimate_form.py."""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.models import Booking, Status
from apps.bookings.selectors import borrowed_of
from apps.customers.models import Customer
from apps.customers.tests.factories import CustomerFactory

DAY = timedelta(days=1)


@pytest.fixture
def event_day():
    return timezone.localdate() + 20 * DAY


def bookings_of(office):
    return Booking.objects.for_business(office.business).for_branch(office.branch)


def new_address(query=""):
    return reverse("bookings:new_estimate", args=[uuid.uuid7()]) + query


def total(page):
    return page.locator("#estimate-total")


def pieces_of(page, name):
    return page.get_by_role("textbox", name=f"Pieces of {name}")


def add_item(page, name, pieces):
    page.get_by_label("Add an item").fill(name)
    page.locator("#found-items").get_by_role("button", name=re.compile(name)).click()
    box = pieces_of(page, name)
    # The next thing to type is how many, and it is typed over.
    expect(box).to_be_focused()
    page.keyboard.type(str(pieces))
    expect(box).to_have_value(str(pieces))


def an_ask_for(page, wanted):
    """The next ask of the form for this, like one more item."""
    return page.expect_request(lambda request: wanted in (request.post_data or ""))


def hold(page, wanted):
    """Holds back every ask for this, as a slow connection does, until a test lets it go."""
    held = []
    page.route(
        "**/bookings/new/**",
        lambda route: (
            held.append(route) if wanted in (route.request.post_data or "") else route.continue_()
        ),
    )
    return held


def is_one_line(day):
    return f"{day:%Y-%m-%d}"


def test_a_booking_from_the_first_call(
    owners_page, office, dish, event_day, send_twice, listening, watching
):
    page = owners_page
    until_quiet = watching(page)
    office.item(20, name="Tray", rent=Decimal("40.00"))
    office.venue.name = "Lake Hall"
    office.venue.save()
    CustomerFactory(business=office.business, name="Pearl Events", place="Hill Town")
    office.booked({dish: 7}, first_day=event_day, now=None)

    page.goto(reverse("bookings:bookings"))
    page.get_by_role("link", name="New estimate").click()
    listening(page.locator("#estimate"))
    page.get_by_label("Find a customer").fill("pearl")
    page.get_by_role("button", name=re.compile("Pearl Events")).click()
    expect(page.locator(".picked")).to_contain_text("Pearl Events")
    # With no ask, so it is lit at once.
    nikah = page.get_by_role("button", name="Nikah")
    nikah.click()
    expect(page.get_by_label("What is it")).to_have_value("Nikah")
    expect(nikah).to_have_attribute("aria-pressed", "true")

    # The times come with the date.
    page.get_by_label("Event date").fill(is_one_line(event_day))
    leaves = f"{event_day - DAY:%a} {(event_day - DAY).day} {event_day - DAY:%b}"
    expect(page.locator("#times-line")).to_contain_text(f"Loading {leaves}, 2:00 PM.")
    page.get_by_label("Venue", exact=True).fill("lake")
    page.locator("#found-venues").get_by_role("button", name=re.compile("Lake Hall")).click()
    expect(page.get_by_label("Venue", exact=True)).to_have_value(str(office.venue))

    add_item(page, "Chafing dish", 5)
    expect(page.get_by_text("2 short.")).to_be_visible()
    expect(page.get_by_role("button", name="Book now")).to_be_disabled()
    # Enter after a count goes back to the search, for the next item, and saves nothing.
    page.keyboard.press("Enter")
    expect(page.get_by_label("Add an item")).to_be_focused()
    add_item(page, "Tray", 12)
    expect(total(page)).to_contain_text("₹1,380")
    expect(total(page)).to_contain_text("17 pieces, 1 item short")

    # Borrowed with one tap: whose it is comes next.
    page.get_by_role("button", name="Borrow 2").click()
    expect(page.get_by_label("Whose it is")).to_be_focused()
    page.keyboard.type("Sample Group")
    expect(pieces_of(page, "Chafing dish")).to_have_value("3")
    expect(total(page)).not_to_contain_text("short")
    expect(total(page)).to_contain_text("₹1,380")

    book = page.get_by_role("button", name="Book now")
    expect(book).to_be_enabled()
    # The ask about what was typed last is a send too, so it must be over.
    until_quiet()
    sent = send_twice(page, book)
    expect(page.get_by_text("It is booked. Its pieces are held from")).to_be_visible()
    assert len([one for one in sent if "do=book" in (one.post_data or "")]) == 1
    made = bookings_of(office).order_by("number").last()
    assert (made.status, made.event, made.venue) == (Status.BOOKED, "Nikah", office.venue)
    assert office.lines(made) == {"Chafing dish": 3, "Tray": 12}
    assert [one.pieces for one in borrowed_of(*office.place, made)] == [2]


def test_a_customer_and_a_venue_are_added_in_place(owners_page, office, dish, event_day, listening):
    page = owners_page
    page.goto(new_address())
    listening(page.locator("#estimate"))
    add_item(page, "Chafing dish", 4)
    page.get_by_label("What is it").fill("Wedding")
    page.get_by_label("Event date").fill(is_one_line(event_day))
    page.get_by_label("Find a customer").fill("Lotus Events")
    expect(page.get_by_text("No customer matches.")).to_be_visible()
    page.get_by_role("button", name="Add a customer").click()
    expect(page.get_by_label("Name", exact=True)).to_have_value("Lotus Events")
    expect(page.get_by_label("Phone, if you want")).to_be_focused()
    page.keyboard.type("12")
    page.get_by_role("button", name="Save customer").click()
    expect(page.locator("#estimate-who .field__error")).to_be_visible()
    page.get_by_label("Phone, if you want").fill("9000000031")
    page.get_by_role("button", name="Save customer").click()
    expect(page.locator(".picked")).to_contain_text("Lotus Events")

    # The saved customer brought a new box for the venue.
    listening(page.locator("#estimate"))
    page.get_by_label("Venue", exact=True).fill("Rose House")
    page.get_by_role("button", name="Add a venue").click()
    expect(page.get_by_label("Town")).to_be_focused()
    page.keyboard.type("Hill Town")
    page.get_by_text("This is the customer's own home").click()
    # Not saved by itself: the estimate takes it along with the same tap.
    page.get_by_role("button", name="Save estimate").click()

    expect(page.get_by_text("Saved. It is estimate")).to_be_visible()
    made = bookings_of(office).get()
    assert made.customer == Customer.objects.for_business(office.business).get(name="Lotus Events")
    assert (str(made.venue), made.venue.customer) == ("Rose House, Hill Town", made.customer)
    assert office.lines(made) == {"Chafing dish": 4}


def test_an_item_added_on_a_slow_network_is_in_the_save_that_comes_right_after(
    owners_page, office, dish, event_day, listening
):
    """The save waits for the answer before it, and then sends the form as it is now."""
    page = owners_page
    tray = office.item(20, name="Tray")
    query = f"?customer={office.customer.pk}"
    page.goto(new_address(query))
    listening(page.locator("#estimate"))
    page.get_by_label("What is it").fill("Wedding")
    page.get_by_label("Event date").fill(is_one_line(event_day))
    add_item(page, "Chafing dish", 4)
    page.get_by_label("Add an item").fill("tray")
    found = page.locator("#found-items").get_by_role("button", name=re.compile("Tray"))
    expect(found).to_be_visible()

    held = []

    def hold(route):
        if "item%3A" in (route.request.post_data or "") and not held:
            held.append(route)
            page.wait_for_timeout(1500)
        route.continue_()

    page.route("**/bookings/new/**", hold)
    found.click()
    page.get_by_role("button", name="Save estimate").click()

    expect(page.get_by_text("Saved. It is estimate")).to_be_visible()
    assert held
    assert office.lines(bookings_of(office).get()) == {"Chafing dish": 4, tray.name: 1}


def test_an_answer_leaves_the_keyboard_to_a_person_who_went_on(
    owners_page, office, dish, listening
):
    """On a weak signal the answer about a tapped venue comes while the next box is typed in. No
    letter is lost, and none lands in another box."""
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    venue = page.get_by_label("Venue", exact=True)
    venue.fill(office.venue.name)
    found = page.locator("#found-venues").get_by_role("button", name=re.compile(office.venue.name))
    expect(found).to_be_visible()

    held = hold(page, "venue%3A")
    with an_ask_for(page, "venue%3A"):
        found.click()
    search = page.get_by_label("Add an item")
    search.click()
    page.keyboard.type("di")
    held.pop().continue_()
    expect(venue).to_have_value(str(office.venue))
    expect(search).to_be_focused()
    page.keyboard.type("sh")
    expect(search).to_have_value("dish")

    # With nobody in another box, an answer still says where to type next.
    page.locator("#found-items").get_by_role("button", name=re.compile("Chafing dish")).click()
    expect(pieces_of(page, "Chafing dish")).to_be_focused()


def test_a_venue_that_is_typed_before_the_answer_about_the_customer_is_not_lost(
    owners_page, office, listening
):
    """On a weak signal a person picks the customer and types the venue at once."""
    page = owners_page
    page.goto(new_address())
    listening(page.locator("#estimate"))
    page.get_by_label("Find a customer").fill(office.customer.name)
    customers = page.locator("#found-customers")
    found = customers.get_by_role("button", name=re.compile(office.customer.name))
    expect(found).to_be_visible()

    held = hold(page, "do=customer%3A")
    with an_ask_for(page, "do=customer%3A"):
        found.click()
    venue = page.get_by_label("Venue", exact=True)
    venue.click()
    page.keyboard.type("Rose")
    held.pop().continue_()
    expect(page.locator(".picked")).to_contain_text(office.customer.name)
    page.keyboard.type(" House")

    expect(venue).to_have_value("Rose House")
    expect(page.get_by_role("button", name="Add a venue")).to_be_visible()


def test_an_answer_leaves_the_keyboard_also_to_a_person_who_goes_on_at_that_very_moment(
    owners_page, office, dish, listening
):
    """htmx puts an answer in its place first, and moves the keyboard a moment later."""
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    venue = page.get_by_label("Venue", exact=True)
    venue.fill(office.venue.name)
    found = page.locator("#found-venues").get_by_role("button", name=re.compile(office.venue.name))
    expect(found).to_be_visible()
    page.evaluate(
        """() => document.addEventListener(
          "htmx:before:settle", () => document.getElementById("item_q").focus(), { once: true }
        )"""
    )

    found.click()

    expect(venue).to_have_value(str(office.venue))
    expect(page.get_by_label("Add an item")).to_be_focused()
    page.keyboard.type("dish")
    expect(page.locator("#found-items").get_by_role("button")).to_contain_text("Chafing dish")


def test_the_times_that_stand_open_stay_open_when_the_event_moves(
    owners_page, office, dish, event_day, listening
):
    page = owners_page
    booking = office.booked({dish: 4}, first_day=event_day, now=None)
    page.goto(reverse("bookings:edit", args=[booking.pk]))
    listening(page.locator("#estimate"))
    page.locator("#estimate-times summary").click()
    page.get_by_label("Loading").fill(f"{event_day - 2 * DAY:%Y-%m-%d}T09:30")
    expect(page.locator("#times-line")).to_contain_text("9:30 AM")

    later = event_day + 5 * DAY
    page.get_by_label("Event date").fill(is_one_line(later))
    expect(page.get_by_label("Loading")).to_be_visible()
    expect(page.get_by_label("Loading")).to_have_value(f"{later - 2 * DAY:%Y-%m-%d}T09:30")
    page.get_by_role("button", name="Save the changes").click()

    expect(page.get_by_text("Saved. What changed is kept under Changes.")).to_be_visible()
    saved = office.saved(booking)
    assert (saved.first_day, saved.last_day) == (later, later)
    assert timezone.localtime(saved.loading_at).date() == later - 2 * DAY


def test_a_refused_form_brings_its_first_wrong_box_into_view(owners_page, office, dish, listening):
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    add_item(page, "Chafing dish", 4)
    page.get_by_role("button", name="Save estimate").click()

    what = page.get_by_label("What is it")
    expect(page.get_by_text("Type what the event is.")).to_be_visible()
    expect(what).to_be_focused()
    expect(what).to_be_in_viewport()
    # And the form still asks and answers.
    expect(pieces_of(page, "Chafing dish")).to_have_value("4")
    listening(page.locator("#estimate"))
    pieces_of(page, "Chafing dish").fill("6")
    expect(total(page)).to_contain_text("₹1,080")


def test_enter_saves_a_customer_and_a_venue_that_are_added_in_place(owners_page, office, listening):
    page = owners_page
    page.goto(new_address())
    listening(page.locator("#estimate"))
    page.get_by_label("Find a customer").fill("Lotus Events")
    page.get_by_role("button", name="Add a customer").click()
    phone = page.get_by_label("Phone, if you want")
    expect(phone).to_be_focused()
    page.keyboard.type("9000000031")
    page.keyboard.press("Enter")
    expect(page.locator(".picked")).to_contain_text("Lotus Events")
    # A slow second Enter does nothing. On the button Change it would take them off again.
    expect(page.locator(".picked")).to_be_focused()
    page.keyboard.press("Enter")

    # The saved customer brought a new box for the venue.
    listening(page.locator("#estimate"))
    page.get_by_label("Venue", exact=True).fill("Rose House")
    page.get_by_role("button", name="Add a venue").click()
    expect(page.get_by_label("Town")).to_be_focused()
    # With no town it says what is missing, and with one it is picked.
    page.keyboard.press("Enter")
    expect(page.locator("#estimate-venue-more .field__error")).to_be_visible()
    page.get_by_label("Town").fill("Hill Town")
    page.get_by_label("Town").press("Enter")
    expect(page.get_by_label("Venue", exact=True)).to_have_value("Rose House, Hill Town")
    expect(page.locator(".picked")).to_contain_text("Lotus Events")
    # The estimate itself is not saved by Enter.
    assert not bookings_of(office).exists()


def test_avail_13_the_number_of_a_holder_stands_close_to_its_own_name(
    owners_page, office, dish, event_day, listening
):
    """Under a long name on a phone, and never as far from it as from the next booking."""
    page = owners_page
    page.set_viewport_size({"width": 320, "height": 800})
    for name in ("Crescent Event Management", "Pearl Events", "Lotus Wedding Planners"):
        customer = CustomerFactory(business=office.business, name=name)
        office.booked({dish: 3}, first_day=event_day, now=None, customer=customer)
    page.goto(new_address(f"?customer={office.customer.pk}&day={is_one_line(event_day)}"))
    listening(page.locator("#estimate"))
    add_item(page, "Chafing dish", 5)
    expect(page.get_by_text("4 short.")).to_be_visible()

    rows = page.locator(".problem__holder").all()

    assert len(rows) == 3
    ends = None
    for row in rows:
        who, has = (one.bounding_box() for one in row.locator("> span").all())
        gap = has["y"] - (who["y"] + who["height"])
        # On one line with it, or right under it.
        assert gap < 4
        if ends is not None:
            assert who["y"] - ends > 4
        ends = has["y"] + has["height"]


def test_two_people_on_one_booking(owners_page, office, dish, event_day, listening):
    first = owners_page
    booking = office.booked({dish: 4}, first_day=event_day, now=None)
    second = first.context.new_page()
    for page in (first, second):
        page.goto(reverse("bookings:edit", args=[booking.pk]))
        listening(page.locator("#estimate"))
    pieces_of(first, "Chafing dish").fill("6")
    first.get_by_role("button", name="Save the changes").click()
    expect(first.get_by_text("Saved. What changed is kept")).to_be_visible()

    second.get_by_label("Site manager").fill("Ravi")
    pieces_of(second, "Chafing dish").fill("2")
    second.get_by_role("button", name="Save the changes").click()
    said = second.get_by_text("Chafing dish: somebody else changed it meanwhile. It is 6 now.")
    expect(said).to_be_in_viewport()
    second.get_by_role("button", name="Save the changes").click()

    expect(second.get_by_text("Saved. What changed is kept")).to_be_visible()
    assert office.lines(booking) == {"Chafing dish": 2}
    assert office.saved(booking).site_manager == "Ravi"


def test_a_half_typed_form_is_not_left_by_a_slip(owners_page, office, dish, listening):
    page = owners_page
    page.goto(new_address())
    listening(page.locator("#estimate"))
    # A search is nothing to lose.
    page.get_by_label("Add an item").fill("dish")
    page.get_by_role("link", name="Availability").locator("visible=true").click()
    expect(page).to_have_url(re.compile("/availability/"))

    page.goto(new_address())
    listening(page.locator("#estimate"))
    page.get_by_label("Note, if any").fill("Two gates")
    page.get_by_role("link", name="Availability").locator("visible=true").click()
    question = page.get_by_role("dialog", name="Not saved yet")
    expect(question.get_by_role("button", name="Stay here")).to_be_focused()
    question.get_by_role("button", name="Stay here").click()
    expect(question).to_be_hidden()
    expect(page.get_by_label("Note, if any")).to_have_value("Two gates")

    page.get_by_role("link", name="Availability").locator("visible=true").click()
    question.get_by_role("button", name="Leave", exact=True).click()
    expect(page).to_have_url(re.compile("/availability/"))


def test_with_no_internet_nothing_typed_is_lost(owners_page, office, dish, event_day, listening):
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    page.get_by_label("What is it").fill("Wedding")
    page.get_by_label("Event date").fill(is_one_line(event_day))
    add_item(page, "Chafing dish", 4)
    expect(total(page)).to_contain_text("₹720")
    page.context.set_offline(True)
    page.get_by_role("button", name="Save estimate").click()
    expect(page.locator("#not-sent")).to_contain_text("Not saved")
    page.context.set_offline(False)

    expect(pieces_of(page, "Chafing dish")).to_have_value("4")
    page.get_by_role("button", name="Save estimate").click()
    expect(page.get_by_text("Saved. It is estimate")).to_be_visible()


def test_book_14_an_error_of_the_server_loses_nothing_typed_and_the_next_tap_saves_once(
    owners_page, office, dish, event_day, listening
):
    """The server failed before it saved. To load the page again would lose all that was typed, so
    the notice asks for the same tap again."""
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    page.get_by_label("What is it").fill("A long wedding")
    page.get_by_label("Event date").fill(is_one_line(event_day))
    add_item(page, "Chafing dish", 4)
    expect(total(page)).to_contain_text("₹720")
    page.route(
        "**/bookings/new/**",
        lambda route: (
            route.fulfill(status=500, body="It broke.")
            if route.request.method == "POST"
            else route.fallback()
        ),
    )
    save = page.get_by_role("button", name="Save estimate")
    save.click()
    notice = page.locator("#not-sent")
    expect(notice).to_contain_text("What you typed is still here. Tap the same button again")
    expect(notice).not_to_contain_text("Load this page")
    expect(page.get_by_label("What is it")).to_have_value("A long wedding")
    expect(pieces_of(page, "Chafing dish")).to_have_value("4")
    assert not bookings_of(office).exists()

    page.unroute("**/bookings/new/**")
    save.click()
    expect(page.get_by_text("Saved. It is estimate")).to_be_visible()
    [made] = bookings_of(office)
    assert (made.event, office.lines(made)) == ("A long wedding", {"Chafing dish": 4})


def test_a_save_that_failed_is_said_until_it_is_sent_again(
    owners_page, office, dish, event_day, listening
):
    """An ask that comes after it says nothing about the save, whether it goes well or not."""
    page = owners_page
    booking = office.booked({dish: 4}, first_day=event_day, now=None)
    page.goto(reverse("bookings:edit", args=[booking.pk]))
    listening(page.locator("#estimate"))
    page.get_by_label("Note, if any").fill("Two gates")
    page.route("**/edit/", lambda route: route.abort())
    page.get_by_role("button", name="Save the changes").click()
    notice = page.locator("#not-sent")
    not_known = "it may be saved already"
    expect(notice).to_contain_text(not_known)

    with page.expect_event("requestfailed"):
        pieces_of(page, "Chafing dish").fill("3")
    page.unroute("**/edit/")
    pieces_of(page, "Chafing dish").fill("2")
    expect(total(page)).to_contain_text("₹360")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text(not_known)

    page.get_by_role("button", name="Save the changes").click()
    expect(page.get_by_text("Saved. What changed is kept")).to_be_visible()
    expect(notice).to_be_hidden()
    assert office.lines(booking) == {"Chafing dish": 2}


def test_a_double_tap_loses_no_name_and_holds_nothing_up(owners_page, office, listening, watching):
    """The button of the first double tap is gone when its second tap is asked. What was tapped
    behind it still goes."""
    page = owners_page
    until_quiet = watching(page)
    page.goto(new_address())
    listening(page.locator("#estimate"))
    page.get_by_label("Find a customer").fill("Rose Events")
    expect(page.get_by_text("No customer matches.")).to_be_visible()
    page.get_by_role("button", name="Add a customer").dblclick()
    page.get_by_role("button", name="Add a borrowed item").dblclick()
    until_quiet()
    expect(page.get_by_label("Name", exact=True)).to_have_value("Rose Events")
    expect(page.locator(".borrowed-line")).to_have_count(1)

    # A later tap leads to the one that is still empty.
    page.get_by_label("Note, if any").focus()
    page.get_by_role("button", name="Add a borrowed item").click()
    expect(page.locator(".borrowed-line").get_by_label("Borrowed item")).to_be_focused()
    expect(page.locator(".borrowed-line")).to_have_count(1)


def test_with_no_script_an_estimate_is_made_and_changed(plain_page, office, dish, event_day):
    page = plain_page
    page.goto(new_address())
    page.get_by_label("Find a customer").fill(office.customer.name)
    # Enter only looks again.
    page.get_by_label("Find a customer").press("Enter")
    page.get_by_role("button", name=re.compile(re.escape(office.customer.name))).click()
    page.get_by_role("button", name="Reception").click()
    page.get_by_label("Event date").fill(is_one_line(event_day))
    page.get_by_label("Add an item").fill("dish")
    page.get_by_label("Add an item").press("Enter")
    expect(page.get_by_text("10 available")).to_be_visible()
    page.get_by_role("button", name=re.compile("Chafing dish")).click()
    pieces_of(page, "Chafing dish").fill("4")
    page.get_by_role("button", name="Save estimate").click()
    expect(page.get_by_text("Saved. It is estimate")).to_be_visible()

    page.get_by_role("link", name="Edit").click()
    pieces_of(page, "Chafing dish").fill("5")
    page.get_by_role("button", name="Save the changes").click()
    expect(page.get_by_text("Saved. What changed is kept")).to_be_visible()
    made = bookings_of(office).get()
    assert (made.event, office.lines(made)) == ("Reception", {"Chafing dish": 5})


def test_two_tabs_from_one_page_lose_nothing(owners_page, office, dish, event_day, listening):
    """Both tabs were opened with one link, so they have one key."""
    first = owners_page
    second = first.context.new_page()
    address = new_address(f"?customer={office.customer.pk}")
    for page, event in ((first, "Wedding"), (second, "Nikah")):
        page.goto(address)
        listening(page.locator("#estimate"))
        page.get_by_label("What is it").fill(event)
        page.get_by_label("Event date").fill(is_one_line(event_day))
        add_item(page, "Chafing dish", 4)
        expect(total(page)).to_contain_text("₹720")
    first.get_by_role("button", name="Save estimate").click()
    expect(first.get_by_text("Saved. It is estimate 1001")).to_be_visible()

    second.get_by_role("button", name="Save estimate").click()
    said = second.get_by_text(f"This page made number 1001 already, for {office.customer.name}.")
    expect(said).to_be_in_viewport()
    expect(second.get_by_label("What is it")).to_have_value("Nikah")
    # The address went along, so this page never opens the other estimate.
    expect(second).not_to_have_url(re.compile(address.split("?")[0]))
    expect(second).to_have_url(re.compile("/bookings/new/"))
    listening(second.locator("#estimate"))
    pieces_of(second, "Chafing dish").fill("5")
    expect(total(second)).to_contain_text("₹900")
    second.get_by_role("button", name="Save estimate").click()

    expect(second.get_by_text("Saved. It is estimate 1002")).to_be_visible()
    made = bookings_of(office).order_by("number")
    assert [(one.event, office.lines(one)) for one in made] == [
        ("Wedding", {"Chafing dish": 4}),
        ("Nikah", {"Chafing dish": 5}),
    ]


def test_a_count_typed_before_its_line_is_there_keeps_every_digit(
    owners_page, office, dish, listening
):
    """On a slow connection the line of a tapped item comes while its count is typed."""
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    page.get_by_label("Add an item").fill("dish")
    found = page.locator("#found-items").get_by_role("button", name=re.compile("Chafing dish"))
    expect(found).to_be_visible()
    held = hold(page, "item%3A")
    with an_ask_for(page, "item%3A"):
        found.click()

    page.keyboard.type("12")
    held.pop().continue_()
    box = pieces_of(page, "Chafing dish")
    expect(box).to_be_focused()
    expect(box).to_have_value("12")
    page.keyboard.type("3")
    expect(box).to_have_value("123")
    # The server counted what was typed, too.
    expect(total(page)).to_contain_text("123 pieces")

    # Later the same box is typed over, as ever.
    page.get_by_label("Note, if any").focus()
    box.focus()
    page.keyboard.type("4")
    expect(box).to_have_value("4")


def test_a_quick_person_goes_on_before_the_line_is_there(owners_page, office, dish, listening):
    """The count, Enter and the next name, all typed while the answer about the item is on its way.
    Nothing is lost, and the second tap on a slow item asks for nothing new."""
    page = owners_page
    office.item(20, name="Tray")
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    search = page.get_by_label("Add an item")
    search.fill("dish")
    found = page.locator("#found-items").get_by_role("button", name=re.compile("Chafing dish"))
    expect(found).to_be_visible()
    held = hold(page, "item%3A")
    with an_ask_for(page, "item%3A"):
        found.click()

    page.keyboard.type("12")
    found.click()
    page.keyboard.press("Enter")
    page.keyboard.type("tr")
    with an_ask_for(page, "item%3A"):
        held.pop().continue_()
    expect(pieces_of(page, "Chafing dish")).to_have_value("12")
    page.keyboard.type("ay")
    held.pop().continue_()

    expect(page.locator("#found-items").get_by_role("button")).to_contain_text("Tray")
    expect(search).to_be_focused()
    expect(search).to_have_value("tray")
    expect(pieces_of(page, "Chafing dish")).to_have_value("12")
    expect(total(page)).to_contain_text("12 pieces")


def test_two_items_tapped_quickly_each_keep_their_own_count(owners_page, office, dish, listening):
    """The answer about the first one comes while the count of the second is typed."""
    page = owners_page
    office.item(20, name="Serving dish")
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    page.get_by_label("Add an item").fill("dish")
    found = page.locator("#found-items").get_by_role("button")
    expect(found).to_have_count(2)
    held = hold(page, "item%3A")
    with an_ask_for(page, "item%3A"):
        found.filter(has_text="Chafing dish").click()
    found.filter(has_text="Serving dish").click()

    page.keyboard.type("1")
    with an_ask_for(page, "item%3A"):
        held.pop().continue_()
    expect(pieces_of(page, "Chafing dish")).to_have_value("1")
    page.keyboard.type("2")
    held.pop().continue_()

    expect(pieces_of(page, "Serving dish")).to_be_focused()
    expect(pieces_of(page, "Serving dish")).to_have_value("12")
    expect(pieces_of(page, "Chafing dish")).to_have_value("1")


def test_the_count_gets_the_keyboard_also_from_the_search(owners_page, office, dish, listening):
    """A tap can leave the keyboard in the search. The answer empties that with a new box, and the
    next thing to type is still how many."""
    page = owners_page
    page.goto(new_address(f"?customer={office.customer.pk}"))
    listening(page.locator("#estimate"))
    search = page.get_by_label("Add an item")
    search.fill("dish")
    found = page.locator("#found-items").get_by_role("button", name=re.compile("Chafing dish"))
    expect(found).to_be_visible()

    found.evaluate("button => button.click()")

    expect(pieces_of(page, "Chafing dish")).to_be_focused()
    expect(search).to_have_value("")


def test_book_now_opens_again_when_the_pieces_came_free_meanwhile(
    owners_page, office, dish, event_day, listening
):
    page = owners_page
    other = office.booked({dish: 7}, first_day=event_day, now=None)
    page.goto(new_address(f"?customer={office.customer.pk}&day={is_one_line(event_day)}"))
    listening(page.locator("#estimate"))
    add_item(page, "Chafing dish", 8)
    expect(page.get_by_text("5 short.")).to_be_visible()
    book = page.get_by_role("button", name="Book now")
    expect(book).to_be_disabled()

    office.cancel(other, now=None)
    page.locator("#item-lines").get_by_role("button", name="Look again").click()

    expect(book).to_be_enabled()
    expect(page.get_by_text("5 short.")).to_have_count(0)
    expect(pieces_of(page, "Chafing dish")).to_have_value("8")
