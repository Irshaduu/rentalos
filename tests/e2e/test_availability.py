"""Availability in a real browser (docs/rules/availability.md): the search and the calendar keep
each other, and the page follows what an item's box over it saves."""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.tests.conftest import Office
from apps.stock.models import Category
from apps.stock.services import make_categories

AVAILABILITY = reverse("home:availability")


@pytest.fixture
def office(owner):
    make_categories(owner.business)
    return Office(branch=owner.branch)


@pytest.fixture
def vessels(office):
    return Category.objects.for_business(office.business).get(name="Serving Vessels")


@pytest.fixture
def next_week(office, vessels):
    """A day in a week with 9 of 10 dishes booked, and with nothing else held."""
    dish = office.item(10, name="Chafing dish", category=vessels)
    office.item(20, name="Tray", category=vessels)
    day = timezone.localdate() + timedelta(days=7)
    office.booked({dish: 9}, first_day=day, now=timezone.now())
    return day


def on_the_calendar(page, day):
    """The day on the calendar, in its month."""
    if day.month != timezone.localdate().month:
        page.get_by_role("link", name="Next month").click()
        expect(page.get_by_role("heading", name=f"{day:%B %Y}")).to_be_visible()
    return page.locator("a.calendar__day").filter(has_text=re.compile(rf"^{day:%a} {day.day} "))


def test_a_picked_day_keeps_the_search_that_was_typed(owners_page, next_week):
    page = owners_page
    page.goto(AVAILABILITY)
    page.get_by_role("searchbox", name="Find an item").fill("dish")
    expect(page.locator(".ledger__row")).to_have_count(1)
    expect(page).to_have_url(re.compile(r"\?q=dish$"))
    expect(page.locator(".ledger__row")).to_contain_text("10")

    on_the_calendar(page, next_week).click()

    expect(page.locator(".calendar__day--ring")).to_contain_text(f"{next_week.day}")
    expect(page.get_by_role("searchbox", name="Find an item")).to_have_value("dish")
    row = page.locator(".ledger__row")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("few left")
    door = page.get_by_role("link", name="Estimate for this day")
    expect(door).to_have_attribute("href", re.compile(rf"\?day={next_week}$"))
    # And what is typed now stays on that day.
    page.get_by_role("searchbox", name="Find an item").fill("")
    expect(page.locator(".ledger__row")).to_have_count(2)
    expect(page.locator(".ledger__row", has_text="Chafing dish")).to_contain_text("few left")
    expect(page).to_have_url(re.compile(rf"\?day={next_week}$"))


def test_a_day_tapped_before_the_search_has_answered_keeps_what_was_typed(owners_page, next_week):
    page = owners_page
    page.goto(AVAILABILITY)
    # Its month first: on a phone the notice about the lost ask lies over the arrows.
    day = on_the_calendar(page, next_week)
    # A weak signal: what is typed gets no answer.
    page.route(
        "**/*",
        lambda route: route.abort() if "hx-request" in route.request.headers else route.continue_(),
    )
    with page.expect_event("requestfailed"):
        page.get_by_role("searchbox", name="Find an item").fill("dish")
    # On a phone the notice covers the way to the next month, which the last days of a month need.
    page.get_by_role("alert").get_by_role("button", name="Close").click()

    day.click()

    expect(page.locator(".calendar__day--ring")).to_contain_text(f"{next_week.day}")
    expect(page.get_by_role("searchbox", name="Find an item")).to_have_value("dish")
    expect(page.locator(".ledger__row")).to_have_count(1)


def test_a_page_left_open_past_midnight_names_the_new_day(owners_page, next_week):
    page = owners_page
    page.goto(AVAILABILITY)
    today = timezone.localdate()
    # As the page stands when it was opened the day before.
    page.evaluate(
        """(day) => {
          document.querySelector("#day-kept [name=day]").value = day;
          document.querySelector("#day-line h2").textContent = "Yesterday";
          document.querySelector("#day-line a").href = `/bookings/new/?day=${day}`;
        }""",
        f"{today - timedelta(days=1)}",
    )

    page.get_by_role("searchbox", name="Find an item").fill("dish")

    expect(page.locator("#day-line h2")).to_contain_text("Today, ")
    door = page.get_by_role("link", name="Estimate for this day")
    expect(door).to_have_attribute("href", re.compile(rf"\?day={today}$"))
    expect(page.locator("#day-kept [name=day]")).to_have_value(f"{today}")


def test_a_count_changed_in_the_box_shows_on_the_page_and_on_the_same_day(
    owners_page, next_week, listening
):
    page = owners_page
    page.goto(f"{AVAILABILITY}?day={next_week}")
    # With the keyboard: a tap in Safari's engine gives a link no focus to come back to.
    page.locator(".ledger__row", has_text="Chafing dish").press("Enter")
    box = page.get_by_role("dialog", name="Chafing dish")
    expect(box.get_by_role("link", name="Booking 1001")).to_be_visible()
    box.get_by_role("link", name="Change the count").click()

    counting = listening(page.get_by_role("dialog", name="Change the count"))
    counting.get_by_text("Take out pieces", exact=True).click()
    counting.get_by_role("textbox", name="How many pieces").fill("3")
    expect(counting.get_by_text("is 2 short.")).to_be_visible()
    counting.get_by_role("button", name="Take out 3 pieces").click()

    # The box is on the picked day again, and the page under it says what is short now.
    expect(box.get_by_text("7 pieces in stock now.")).to_be_visible()
    expect(box.get_by_text("2 short.")).to_be_visible()
    notice = page.locator("#day-short")
    expect(notice).to_contain_text("Bookings hold more than you own on this day:")
    expect(notice).to_contain_text("Chafing dish")
    expect(page.locator(".ledger__row", has_text="Chafing dish")).to_contain_text("2 short")
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()
    expect(page.locator(".ledger__row", has_text="Chafing dish")).to_be_focused()


def test_the_page_works_with_no_script(plain_page, next_week):
    page = plain_page
    page.goto(AVAILABILITY)
    on_the_calendar(page, next_week).click()
    page.get_by_role("searchbox", name="Find an item").fill("dish")
    page.keyboard.press("Enter")

    row = page.locator(".ledger__row")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("few left")
    row.click()
    # The item is a page of its own here, and Close leads back to the day.
    page.get_by_role("link", name="Close").click()
    expect(page.locator(".calendar__day--ring")).to_contain_text(f"{next_week.day}")
    page.locator(".ledger__row", has_text="Chafing dish").click()
    page.get_by_role("link", name="Booking 1001").click()
    expect(page).to_have_url(re.compile(r"/bookings/[0-9a-f-]+/$"))
