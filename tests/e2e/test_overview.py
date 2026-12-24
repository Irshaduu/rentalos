"""The Overview in a real browser (docs/rules/overview.md): another month comes in the place of the
shown one, what an item's box saves goes off the list under it, and a list that was opened stays
open through both."""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.home.selectors import month_away

OVERVIEW = reverse("home:overview")


@pytest.fixture
def next_month():
    return month_away(timezone.localdate(), 1)


@pytest.fixture
def rented(office, dish, next_month):
    """An event of the next month, with a rent of 540."""
    return office.booked({dish: 3}, first_day=next_month, now=timezone.now() - timedelta(days=1))


def month_of(page):
    return page.locator("#month-title")


def open_the_long_list(page, office):
    """Opens the rest of the items with no purchase price, which are many."""
    for n in range(12):
        office.item(1, name=f"Lamp {n:02}", rent=Decimal(5), purchase_price=None)
    page.goto(OVERVIEW)
    page.get_by_text("8 more items with no purchase price").click()
    expect(page.get_by_text("Lamp 11")).to_be_visible()


def test_over_3_another_month_comes_in_its_place_and_the_address_keeps_it(
    owners_page, rented, next_month
):
    page = owners_page
    page.goto(OVERVIEW)
    this_month = month_of(page).inner_text()
    arrow = page.locator("#month-after")
    arrow.scroll_into_view_if_needed()
    before = page.evaluate("window.scrollY")

    arrow.click()

    expect(month_of(page)).to_have_text(f"{next_month:%B %Y}")
    expect(page.locator(".stat", has_text="Rent booked")).to_contain_text("₹540")
    expect(page.locator(".ledger--earn")).to_contain_text("Chafing dish")
    assert abs(page.evaluate("window.scrollY") - before) < 5
    expect(page).to_have_url(re.compile(rf"{OVERVIEW}\?month={next_month:%Y-%m}$"))

    page.get_by_role("link", name="This month").click()
    expect(month_of(page)).to_have_text(this_month)
    expect(page).to_have_url(re.compile(rf"{OVERVIEW}$"))

    arrow.click()
    expect(month_of(page)).to_have_text(f"{next_month:%B %Y}")
    page.reload()
    expect(month_of(page)).to_have_text(f"{next_month:%B %Y}")
    page.get_by_role("link", name="This month").click()
    expect(month_of(page)).to_have_text(this_month)


def test_over_3_another_month_moves_nothing_above_it_with_a_long_list_open(
    owners_page, office, rented, next_month
):
    page = owners_page
    open_the_long_list(page, office)
    arrow = page.locator("#month-after")
    arrow.scroll_into_view_if_needed()
    before = month_of(page).bounding_box()["y"]

    arrow.click()

    expect(month_of(page)).to_have_text(f"{next_month:%B %Y}")
    expect(page.get_by_text("Lamp 11")).to_be_visible()
    assert abs(month_of(page).bounding_box()["y"] - before) < 5


def test_over_3_the_keyboard_keeps_its_place_when_its_button_goes(owners_page, next_month):
    page = owners_page
    last = month_away(timezone.localdate(), 12)
    page.goto(f"{OVERVIEW}?month={month_away(last, -2):%Y-%m}")
    arrow = page.locator("#month-after")

    arrow.press("Enter")
    expect(month_of(page)).to_have_text(f"{month_away(last, -1):%B %Y}")
    expect(arrow).to_be_focused()
    arrow.press("Enter")
    expect(arrow).to_have_count(0)
    expect(month_of(page)).to_have_text(f"{last:%B %Y}")
    expect(month_of(page)).to_be_focused()

    page.get_by_role("link", name="This month").press("Enter")
    expect(month_of(page)).to_have_text(f"{timezone.localdate():%B %Y}")
    expect(month_of(page)).to_be_focused()


def test_over_2_a_price_typed_in_the_box_takes_its_item_off_the_list(
    owners_page, office, rented, next_month, listening
):
    page = owners_page
    office.item(2, name="Fountain", purchase_price=None)
    office.item(2, name="Samovar", purchase_price=None)
    page.goto(f"{OVERVIEW}?month={next_month:%Y-%m}")
    needs = page.locator(".ledger--needs")

    needs.get_by_role("link", name="Fountain").click()
    box = page.get_by_role("dialog", name="Fountain")
    box.get_by_role("link", name="Edit").click()
    form = listening(page.get_by_role("dialog", name="Edit"))
    form.get_by_label("Purchase price").fill("1250.50")
    form.get_by_role("button", name="Save").click()

    expect(box.get_by_text("₹1,250.50 a piece")).to_be_visible()
    expect(needs.get_by_text("Fountain")).to_have_count(0)
    expect(needs.get_by_text("Samovar")).to_have_count(1)
    # The month that was open stays.
    expect(month_of(page)).to_have_text(f"{next_month:%B %Y}")


def test_over_2_a_long_list_stays_open_when_a_price_is_typed_from_it(
    owners_page, office, listening
):
    page = owners_page
    open_the_long_list(page, office)

    page.get_by_role("link", name="Lamp 10").click()
    box = page.get_by_role("dialog", name="Lamp 10")
    box.get_by_role("link", name="Edit").click()
    form = listening(page.get_by_role("dialog", name="Edit"))
    form.get_by_label("Purchase price").fill("80")
    form.get_by_role("button", name="Save").click()

    expect(page.get_by_text("7 more items with no purchase price")).to_be_visible()
    box.get_by_role("button", name="Close").or_(box.get_by_role("link", name="Close")).click()
    expect(page.get_by_role("link", name="Lamp 10")).to_have_count(0)
    expect(page.get_by_role("link", name="Lamp 11")).to_be_visible()


def test_with_no_script_every_way_of_the_page_still_works(plain_page, office, rented, next_month):
    page = plain_page
    for n in range(6):
        office.item(1, name=f"Lamp {n}", rent=Decimal(5), purchase_price=None)
    page.goto(OVERVIEW)

    page.get_by_text("more items with no purchase price").click()
    expect(page.get_by_text("Lamp 5")).to_be_visible()
    page.locator("#month-after").click()
    expect(month_of(page)).to_have_text(f"{next_month:%B %Y}")
    expect(month_of(page)).to_be_in_viewport()
    page.locator(".ledger--earn .ledger__row").click()
    expect(page.get_by_role("heading", name="Chafing dish")).to_be_visible()
