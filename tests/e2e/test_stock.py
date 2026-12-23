"""The Stock list in a real browser (docs/rules/stock.md; docs/design/stock.md): it follows what a
box over it saves, and the person keeps their place."""

import re

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from apps.businesses.tests.factories import GodownFactory
from apps.stock.models import Category
from apps.stock.services import make_categories
from apps.stock.tests.factories import item_with

STOCK = reverse("stock:stock")


@pytest.fixture
def vessels(owner):
    """The usual category of a business that is set up, with its godown and no items."""
    GodownFactory(branch=owner.branch)
    make_categories(owner.business)
    return Category.objects.for_business(owner.business).get(name="Serving Vessels")


def scrolled(page):
    return page.evaluate("Math.round(window.scrollY)")


def test_a_save_in_a_box_keeps_the_place_on_the_list(owners_page, owner, vessels):
    page = owners_page
    for n in range(1, 31):
        item_with(20, owner.branch, name=f"Tray {n:02}", category=vessels)
    page.goto(STOCK)
    row = page.get_by_role("link", name="Tray 30")
    box = page.get_by_role("dialog", name="Tray 30")
    row.press("Enter")
    expect(box).to_be_visible()
    place = scrolled(page)
    assert place > 0

    box.get_by_role("link", name="Change the count").click()
    counting = page.get_by_role("dialog", name="Change the count")
    counting.get_by_role("textbox", name="How many pieces").fill("5")
    counting.get_by_role("button", name="Add 5 pieces").click()

    expect(box.get_by_text("25 pieces in stock now.")).to_be_visible()
    expect(page.locator(".stock-row", has_text="Tray 30")).to_contain_text("25")
    assert scrolled(page) == place
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()
    # The keyboard goes on from the row that opened the box.
    expect(row).to_be_focused()
    assert scrolled(page) == place


def test_the_first_items_are_added_one_after_another(owners_page, vessels):
    page = owners_page
    page.goto(STOCK)
    search = page.get_by_role("searchbox")
    opener = page.get_by_role("link", name="Add item")
    box = page.get_by_role("dialog", name="Add an item")
    name = box.get_by_label("Name")
    expect(page.get_by_role("heading", name="No items yet")).to_be_visible()
    expect(search).to_be_hidden()

    def add(typed):
        name.fill(typed)
        box.get_by_label("Pieces you own").fill("40")
        box.get_by_label("Rent for one piece").fill("180")
        box.get_by_role("button", name="Save and add another").click()
        expect(box.get_by_text(f"{typed} is in the stock list. Now the next one.")).to_be_visible()

    opener.press("Enter")
    add("Chafing dish, steel")
    add("Ladle")
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()

    # The search and the chips came with the first item.
    expect(page.locator(".stock-row")).to_have_count(2)
    expect(page.get_by_role("link", name=re.compile("^Serving Vessels 2"))).to_be_visible()
    search.press_sequentially("chafing,")
    expect(page.locator(".stock-row")).to_have_count(1)
    expect(page.locator(".stock-row mark")).to_have_text("Chafing")
    expect(search).to_be_focused()

    # The button opens a new form, though its first key is used.
    expect(opener).to_be_visible()
    opener.press("Enter")
    expect(box).to_be_visible()
    expect(name).to_have_value("")
    add("Water jug")
