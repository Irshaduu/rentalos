"""Stock in a real browser (docs/rules/stock.md; docs/design/stock.md): the list follows what a box
over it saves, and the person keeps their place; and a photo is made smaller before it is sent
(static/js/photo.js)."""

import re
import uuid

import pytest
from django.core.signals import request_started
from django.urls import reverse
from PIL import ExifTags, Image
from playwright.sync_api import expect

from apps.businesses.tests.factories import GodownFactory
from apps.core.tests.photos import file_of, picture_in
from apps.stock.models import Category, ItemPhoto
from apps.stock.services import make_categories
from apps.stock.tests.factories import ItemPhotoFactory, item_with

STOCK = reverse("stock:stock")


@pytest.fixture
def vessels(owner):
    """The usual category of a business that is set up, with its godown and no items."""
    GodownFactory(branch=owner.branch)
    make_categories(owner.business)
    return Category.objects.for_business(owner.business).get(name="Serving Vessels")


@pytest.fixture(scope="session")
def phone_photo():
    """A photo as a phone makes it: big, held upright, and saying where it was taken."""
    details = Image.Exif()
    details[ExifTags.Base.Orientation] = 6
    details.get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSMapDatum] = "SecretPlace"
    scene = Image.effect_noise((2600, 1950), 60).convert("RGB")
    return {
        "name": "IMG_0001.JPG",
        "mimeType": "image/jpeg",
        "buffer": file_of(scene, quality=95, exif=details).read(),
    }


def sent_by(page):
    """Every form that the page sends from now on, as bytes: a list that goes on growing."""
    sent = []

    def keep(route):
        if route.request.method == "POST":
            sent.append(route.request.post_data_buffer or b"")
        route.fallback()

    page.route("**/stock/**", keep)
    return sent


def is_loaded(picture):
    """Whether a picture came, and not only its place."""
    return picture.evaluate("async picture => { await picture.decode(); return true; }")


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


def test_stock_17_a_new_items_photo_shows_at_once_and_is_sent_small(
    owners_page, owner, vessels, phone_photo
):
    page = owners_page
    item_with(5, owner.branch, name="Ladle", category=vessels)
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").press("Enter")
    box = page.get_by_role("dialog", name="Add an item")
    sent = sent_by(page)

    box.get_by_label("Add a photo").set_input_files(phone_photo)

    expect(box.get_by_text("Photo added")).to_be_visible()
    expect(box.locator("canvas")).to_be_visible()
    expect(box.get_by_text("Change", exact=True)).to_be_visible()
    assert sent == []

    # Refused for its name. The photo comes back with everything typed.
    box.get_by_label("Name").fill("Ladle")
    box.get_by_label("Pieces you own").fill("40")
    box.get_by_label("Rent for one piece").fill("180")
    box.get_by_role("button", name="Save item").click()
    expect(box.get_by_text("The stock already has an item with this name.")).to_be_visible()
    expect(box.get_by_text("Photo added")).to_be_visible()
    expect(box.get_by_text("Choose the photo again")).to_have_count(0)

    box.get_by_label("Name").fill("Water jug")
    box.get_by_role("button", name="Save and add another").click()
    expect(box.get_by_text("Now the next one.")).to_be_visible()
    # The next item starts with no photo.
    expect(box.get_by_text("Photo added")).to_be_hidden()
    expect(box.get_by_text("A plain phone photo is enough.")).to_be_visible()

    assert len(sent) == 2
    assert all(len(form) < len(phone_photo["buffer"]) / 2 for form in sent)
    assert not any(b"SecretPlace" in form for form in sent)
    photo = ItemPhoto.objects.for_business(owner.business).get(item__name="Water jug")
    # Upright, as it was held.
    assert picture_in(photo.big).size == (900, 1200)
    page.keyboard.press("Escape")
    assert is_loaded(page.locator(".stock-row", has_text="Water jug").locator("img"))


def test_stock_17_a_photo_chosen_in_the_items_box_is_sent_at_once(
    owners_page, owner, vessels, phone_photo
):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    row = page.locator(".stock-row", has_text="Tray")
    row.press("Enter")
    box = page.get_by_role("dialog", name="Tray")
    sent = sent_by(page)

    box.get_by_label("Add a photo").set_input_files(phone_photo)

    expect(box.get_by_text("Photo saved. It shows in the stock list.")).to_be_visible()
    assert is_loaded(box.get_by_role("img", name="Photo of Tray"))
    expect(box.get_by_role("button", name="Save the photo")).to_be_hidden()
    first = row.locator("img").get_attribute("src")

    box.get_by_label("Change the photo").set_input_files(phone_photo)

    # The list under the box follows.
    expect(row.locator("img")).not_to_have_attribute("src", first)
    assert len(sent) == 2


def test_stock_19_a_file_that_is_no_photo_is_refused_before_it_is_sent(owners_page, owner, vessels):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    no_photo = {"name": "list.jpg", "mimeType": "image/jpeg", "buffer": b"This is no photo."}
    sent = sent_by(page)
    page.goto(STOCK)

    for opener, title in (("Tray", "Tray"), ("Add item", "Add an item")):
        page.get_by_role("link", name=opener).press("Enter")
        box = page.get_by_role("dialog", name=title)
        file_box = box.get_by_label("Add a photo")
        file_box.set_input_files(no_photo)
        expect(box.get_by_role("alert")).to_contain_text("This file is not a photo we can open.")
        expect(box.get_by_role("button", name="Save the photo")).to_be_hidden()
        assert file_box.evaluate("box => box.files.length") == 0
        page.keyboard.press("Escape")
        expect(box).to_be_hidden()

    assert sent == []


def test_a_photo_that_did_not_go_can_be_sent_again(owners_page, owner, vessels, phone_photo):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    page.locator(".stock-row", has_text="Tray").press("Enter")
    box = page.get_by_role("dialog", name="Tray")
    page.context.set_offline(True)

    box.get_by_label("Add a photo").set_input_files(phone_photo)

    expect(page.locator("#not-sent")).to_be_visible()
    again = box.get_by_role("button", name="Save the photo")
    expect(again).to_be_visible()
    page.context.set_offline(False)
    again.click()
    expect(box.get_by_role("img", name="Photo of Tray")).to_be_visible()


def test_stock_17_with_no_script_a_photo_is_sent_whole(plain_page, owner, vessels, phone_photo):
    page = plain_page
    item = item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(reverse("stock:item", args=[item.pk]))

    page.get_by_label("Add a photo").set_input_files(phone_photo)
    with page.expect_navigation():
        page.get_by_role("button", name="Save the photo").click()

    expect(page.get_by_role("img", name="Photo of Tray")).to_be_visible()
    # The server made it small, and turned it.
    photo = ItemPhoto.objects.for_business(owner.business).get(item=item)
    assert picture_in(photo.big).size == (900, 1200)
    # A new item takes a photo with its form, too.
    page.goto(reverse("stock:new_item", args=[uuid.uuid7()]))
    page.get_by_label("Add a photo").set_input_files(phone_photo)
    page.get_by_label("Name").fill("Ladle")
    page.get_by_label("Pieces you own").fill("40")
    page.get_by_label("Rent for one piece").fill("180")
    with page.expect_navigation():
        page.get_by_role("button", name="Save item").click()
    expect(page.locator(".stock-row", has_text="Ladle").locator("img")).to_have_count(1)


def test_stock_18_the_phone_asks_for_each_photo_once(owners_page, owner, vessels):
    page = owners_page
    item = item_with(20, owner.branch, name="Tray", category=vessels)
    ItemPhotoFactory(business=owner.business, item=item)
    asked = []

    # What reaches the site, not what the page asks its own browser for.
    def count(environ, **more):
        if "/photos/" in environ["PATH_INFO"]:
            asked.append(environ["PATH_INFO"].rsplit("/", 2)[1])

    request_started.connect(count)
    try:
        for _ in range(3):
            page.goto(STOCK)
            row = page.locator(".stock-row", has_text="Tray")
            assert is_loaded(row.locator("img"))
            row.press("Enter")
            assert is_loaded(page.get_by_role("img", name="Photo of Tray"))
    finally:
        request_started.disconnect(count)

    assert asked == ["small", "big"]
