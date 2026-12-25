"""Stock in a real browser (docs/rules/stock.md; docs/design/stock.md): the list follows what a box
over it saves, and the person keeps their place; and a photo is made smaller before it is sent
(static/js/photo.js)."""

import contextlib
import re
import uuid

import pytest
from django.core.signals import request_started
from django.urls import reverse
from PIL import ExifTags, Image
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import expect

from apps.businesses.tests.factories import GodownFactory
from apps.core import pictures
from apps.core.tests.photos import BLUE, file_of, is_near, picture_in
from apps.stock.models import Category, ItemPhoto
from apps.stock.services import make_categories
from apps.stock.tests.factories import ItemPhotoFactory, item_with

STOCK = reverse("stock:stock")

#: Stands in for a slow phone: each photo waits to be made smaller until the test says go. The
#: photos go one by one, in the order they were chosen.
SLOW_PHONE = """
const make = window.createImageBitmap;
const waiting = [];
window.createImageBitmap = async (...given) => {
  await new Promise((go) => waiting.push(go));
  return make.apply(window, given);
};
window.makeOnePhoto = () => waiting.shift()();
"""
MAKE_ONE_PHOTO = "window.makeOnePhoto()"

#: Looks at the top and at the foot of a part of the page.
NOTHING_COVERS_IT = """part => {
  const { left, width, top, bottom } = part.getBoundingClientRect();
  return [top + 2, bottom - 2].every((y) =>
    part.contains(document.elementFromPoint(left + width / 2, y)));
}"""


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


def photo_of(colour, name="photo.jpg"):
    """A plain photo in one colour, as Playwright chooses it."""
    file = file_of(Image.new("RGB", (400, 300), colour))
    return {"name": name, "mimeType": "image/jpeg", "buffer": file.read()}


NO_PHOTO = {"name": "list.jpg", "mimeType": "image/jpeg", "buffer": b"This is no photo."}


def sent_by(page):
    """Every form that the page sends from now on: a list that goes on growing."""
    sent = []
    page.on("request", lambda request: sent.append(request) if request.method == "POST" else None)
    return sent


@pytest.fixture
def received(monkeypatch):
    """Every photo file that reaches the site, as bytes: a list that goes on growing. It is read
    there, because Playwright leaves the file out of what Safari's engine says it sent."""
    files = []
    read = pictures.read_picture

    def keep(file):
        files.append(file.read())
        return read(file)

    monkeypatch.setattr(pictures, "read_picture", keep)
    return files


def held_sends(page):
    """Holds every form that the page sends, as on a slow network, until the test lets it go on."""
    held = []

    def hold(route):
        if route.request.method == "POST":
            held.append(route)
        else:
            route.fallback()

    page.route("**/stock/**", hold)
    return held


def fill_item(box, name):
    box.get_by_label("Name").fill(name)
    box.get_by_label("Pieces you own").fill("40")
    box.get_by_label("Rent for one piece").fill("180")


def is_small(file, photo):
    """Whether this is the small copy of the photo, and says nothing of where it was taken."""
    return (
        max(picture_in(file).size) == 1600
        and len(file) < len(photo["buffer"]) / 2
        and b"SecretPlace" not in file
    )


def is_loaded(picture):
    """Whether a picture came, and not only its place."""
    return picture.evaluate("async picture => { await picture.decode(); return true; }")


def scrolled(page):
    return page.evaluate("Math.round(window.scrollY)")


def test_a_save_in_a_box_keeps_the_place_on_the_list(owners_page, owner, vessels, listening):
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
    counting = listening(page.get_by_role("dialog", name="Change the count"))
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


def test_a_late_answer_never_covers_a_newer_search(owners_page, owner, vessels, listening):
    """A save asks for the list again. On a weak signal that answer can come after the answer to
    what the person typed next."""
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    item_with(20, owner.branch, name="Ladle", category=vessels)
    page.goto(STOCK)
    late = []

    def hold(route):
        if route.request.method == "GET" and not late:
            late.append(route)
        else:
            route.fallback()

    page.get_by_role("link", name="Tray").click()
    page.get_by_role("dialog").get_by_role("link", name="Change the count").click()
    counting = listening(page.get_by_role("dialog", name="Change the count"))
    counting.get_by_role("textbox", name="How many pieces").fill("5")
    the_list = re.compile(re.escape(STOCK) + r"(\?.*)?$")
    page.route(the_list, hold)
    # The list is asked for a moment after the box shows what was saved.
    with page.expect_request(the_list):
        counting.get_by_role("button", name="Add 5 pieces").click()
    expect(page.get_by_role("dialog").get_by_text("25 pieces in stock now.")).to_be_visible()
    page.keyboard.press("Escape")
    assert len(late) == 1

    page.get_by_role("searchbox").press_sequentially("ladle")
    rows = page.locator(".stock-row")
    expect(rows).to_have_count(1)
    # The page may have given the first ask up by now.
    with contextlib.suppress(BrowserError):
        late[0].continue_()
    page.wait_for_timeout(500)
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Ladle")


def test_the_search_shows_one_sign_to_clear_it(owners_page, owner, vessels):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    search = page.get_by_role("searchbox")
    ours = page.get_by_role("link", name="Clear the search")
    search.fill("tray")
    expect(page.locator(".stock-row mark")).to_have_text("Tray")
    expect(ours).to_be_visible()

    # No test can ask a page for the browser's own sign. So it is looked for in a picture of the
    # box's right end, with ours taken away: one plain colour is no sign.
    ours.evaluate("link => { link.style.visibility = 'hidden'; }")
    box = search.bounding_box()
    right_end = {
        "x": box["x"] + box["width"] - 110,
        "y": box["y"] + 6,
        "width": 100,
        "height": box["height"] - 12,
    }
    assert len(picture_in(page.screenshot(clip=right_end)).getcolors()) == 1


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
        fill_item(box, typed)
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


def test_stock_1_a_phone_shows_saved_and_the_new_row_together_in_a_long_list(
    owners_page, owner, vessels
):
    page = owners_page
    page.set_viewport_size({"width": 375, "height": 667})
    for n in range(1, 31):
        item_with(20, owner.branch, name=f"Tray {n:02}", category=vessels)
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").click()
    box = page.get_by_role("dialog", name="Add an item")
    fill_item(box, "Tray of brass")
    box.get_by_role("button", name="Save item").click()

    said = page.get_by_text("Saved. Tray of brass is in the stock list.")
    row = page.get_by_role("link", name="Tray of brass")
    for shown in (said, row):
        # Safari's engine leaves half a pixel of the row to the edge of its card.
        expect(shown).to_be_in_viewport(ratio=0.95)
        # Nor does the bar at the top, or the one at the foot, cover any of it.
        assert shown.evaluate(NOTHING_COVERS_IT)
    assert scrolled(page) > 0


def test_stock_17_a_new_items_photo_shows_at_once_and_is_sent_small(
    owners_page, owner, vessels, phone_photo, received
):
    page = owners_page
    item_with(5, owner.branch, name="Ladle", category=vessels)
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").press("Enter")
    box = page.get_by_role("dialog", name="Add an item")

    box.get_by_label("Add a photo").set_input_files(phone_photo)

    expect(box.get_by_text("Photo added")).to_be_visible()
    expect(box.locator("canvas")).to_be_visible()
    expect(box.get_by_text("Change", exact=True)).to_be_visible()
    assert received == []

    # Refused for its name. The photo comes back with everything typed.
    fill_item(box, "Ladle")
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

    assert len(received) == 2
    assert all(is_small(file, phone_photo) for file in received)
    photo = ItemPhoto.objects.for_business(owner.business).get(item__name="Water jug")
    # Upright, as it was held.
    assert picture_in(photo.big).size == (900, 1200)
    page.keyboard.press("Escape")
    assert is_loaded(page.locator(".stock-row", has_text="Water jug").locator("img"))


def test_stock_17_a_save_right_after_choosing_waits_for_the_small_photo(
    owners_page, owner, vessels, phone_photo, received
):
    page = owners_page
    page.add_init_script(SLOW_PHONE)
    item_with(5, owner.branch, name="Ladle", category=vessels)
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").press("Enter")
    box = page.get_by_role("dialog", name="Add an item")
    save = box.get_by_role("button", name="Save item")
    sent = sent_by(page)
    fill_item(box, "Ladle")

    # Another photo is chosen before the first one is ready.
    box.get_by_label("Add a photo").set_input_files(phone_photo)
    box.get_by_label("Add a photo").set_input_files(photo_of(BLUE))
    save.click()
    box.get_by_label("Name").press("Enter")

    expect(save).to_have_attribute("aria-busy", "true")
    page.evaluate(MAKE_ONE_PHOTO)
    # A send would leave at once. Half a second makes sure that none does.
    page.wait_for_timeout(500)
    expect(save).to_have_attribute("aria-busy", "true")
    assert sent == []
    page.evaluate(MAKE_ONE_PHOTO)

    # Refused for its name: the photo that comes back is the one chosen last.
    expect(box.get_by_text("The stock already has an item with this name.")).to_be_visible()
    expect(box.get_by_text("Photo added")).to_be_visible()
    assert len(sent) == 1
    # Now a big one, with Save tapped at once.
    box.get_by_label("Change").set_input_files(phone_photo)
    box.get_by_label("Name").fill("Water jug")
    save.click()
    page.evaluate(MAKE_ONE_PHOTO)
    expect(page.get_by_text("Water jug is in the stock list.")).to_be_visible()

    assert [picture_in(file).size for file in received] == [(400, 300), (1200, 1600)]
    assert is_near(picture_in(received[0]).getpixel((200, 150)), BLUE)
    assert is_small(received[1], phone_photo)


def test_a_photo_that_cannot_be_opened_stops_the_save_that_waits_for_it(owners_page, vessels):
    page = owners_page
    page.add_init_script(SLOW_PHONE)
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").press("Enter")
    box = page.get_by_role("dialog", name="Add an item")
    save = box.get_by_role("button", name="Save item")
    sent = sent_by(page)
    fill_item(box, "Ladle")

    box.get_by_label("Add a photo").set_input_files(NO_PHOTO)
    save.click()
    page.evaluate(MAKE_ONE_PHOTO)

    problem = box.get_by_role("alert")
    expect(problem).to_contain_text("This file is not a photo we can open.")
    expect(problem).to_be_in_viewport()
    expect(save).not_to_have_attribute("aria-busy", "true")
    assert sent == []
    # The next tap saves the item with no photo (STOCK-19).
    save.click()
    expect(page.get_by_text("Ladle is in the stock list.")).to_be_visible()


def test_a_photo_chosen_after_a_send_never_comes_back_as_the_one_before(
    owners_page, owner, vessels
):
    page = owners_page
    page.add_init_script(SLOW_PHONE)
    item_with(5, owner.branch, name="Ladle", category=vessels)
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").press("Enter")
    box = page.get_by_role("dialog", name="Add an item")
    fill_item(box, "Ladle")
    box.get_by_label("Add a photo").set_input_files(photo_of("red"))
    page.evaluate(MAKE_ONE_PHOTO)
    expect(box.get_by_text("Photo added")).to_be_visible()
    held = held_sends(page)
    with page.expect_request(lambda request: request.method == "POST"):
        box.get_by_role("button", name="Save item").click()

    box.get_by_label("Change").set_input_files(photo_of(BLUE))
    held[0].continue_()

    expect(box.get_by_text("The stock already has an item with this name.")).to_be_visible()
    expect(box.get_by_text("Choose the photo again")).to_be_visible()
    expect(box.get_by_text("Photo added")).to_be_hidden()


def test_a_box_closed_while_its_photo_is_made_sends_nothing(owners_page, owner, vessels):
    page = owners_page
    page.add_init_script(SLOW_PHONE)
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    page.locator(".stock-row", has_text="Tray").press("Enter")
    box = page.get_by_role("dialog", name="Tray")
    sent = sent_by(page)
    box.get_by_label("Add a photo").set_input_files(photo_of(BLUE))
    page.keyboard.press("Escape")
    expect(box).to_be_hidden()

    page.evaluate(MAKE_ONE_PHOTO)

    # The photo is ready when its button is free again. A send would leave right after that.
    expect(page.locator("#item-photo [aria-busy=true]")).to_have_count(0)
    page.wait_for_timeout(1000)
    assert sent == []


def test_an_answer_that_comes_late_never_takes_the_place_of_an_open_box(
    owners_page, owner, vessels
):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    row = page.locator(".stock-row", has_text="Tray")
    tray = page.get_by_role("dialog", name="Tray")
    adding = page.get_by_role("dialog", name="Add an item")
    name = adding.get_by_label("Name")
    held = held_sends(page)

    def send_a_photo_and_go_on(words):
        """Chooses a photo, closes the box while it is on its way, and starts a new item."""
        row.press("Enter")
        with page.expect_request(lambda request: request.method == "POST"):
            tray.get_by_label(words).set_input_files(photo_of(BLUE))
        page.keyboard.press("Escape")
        expect(tray).to_be_hidden()
        page.get_by_role("link", name="Add item").press("Enter")
        name.fill("Water jug")

    send_a_photo_and_go_on("Add a photo")
    held.pop().continue_()
    # The list under the box follows, and what is typed stays.
    expect(row.locator("img")).to_have_count(1)
    expect(name).to_have_value("Water jug")
    expect(page.locator("#not-sent")).to_be_hidden()

    # One that was not saved is never lost without a word.
    page.keyboard.press("Escape")
    send_a_photo_and_go_on("Change the photo")
    held.pop().fulfill(status=422, content_type="text/html", body="<p>Refused</p>")
    expect(adding.locator("#not-sent")).to_contain_text("may not be saved")
    expect(name).to_have_value("Water jug")


def test_a_closed_box_opens_again_only_for_a_form_that_was_refused(owners_page, owner, vessels):
    page = owners_page
    item_with(5, owner.branch, name="Ladle", category=vessels)
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    row = page.locator(".stock-row", has_text="Tray")
    box = page.locator("#box")
    held = held_sends(page)

    def change_the_name(typed):
        row.press("Enter")
        box.get_by_role("link", name="Edit the item").click()
        box.get_by_label("Name", exact=True).fill(typed)
        with page.expect_request(lambda request: request.method == "POST"):
            box.get_by_role("button", name="Save").click()
        page.keyboard.press("Escape")
        expect(box).to_be_hidden()

    change_the_name("Tray, round")
    held.pop().continue_()
    expect(row).to_contain_text("Tray, round")
    expect(box).to_be_hidden()

    change_the_name("Ladle")
    held.pop().continue_()
    expect(box.get_by_text("The stock already has an item with this name.")).to_be_visible()


def test_a_box_closed_as_its_answer_comes_in_stays_closed(owners_page, vessels):
    page = owners_page
    page.goto(STOCK)
    page.get_by_role("link", name="Add item").click()
    box = page.get_by_role("dialog", name="Add an item")
    fill_item(box, "Tray")
    # A quick Escape, right after the answer is in the box, and before htmx says that it is.
    page.evaluate(
        """() => {
          const box = document.getElementById("box");
          new MutationObserver(() => box.close()).observe(box, { childList: true });
        }"""
    )

    box.get_by_role("button", name="Save and add another").click()

    # The list under it follows after the box, so by then the box had its chance to open.
    expect(page.locator(".stock-row")).to_have_count(1)
    expect(page.locator("#box")).to_be_hidden()


def test_stock_17_a_photo_chosen_in_the_items_box_is_sent_at_once(
    owners_page, owner, vessels, phone_photo, received
):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    page.goto(STOCK)
    row = page.locator(".stock-row", has_text="Tray")
    row.press("Enter")
    box = page.get_by_role("dialog", name="Tray")

    box.get_by_label("Add a photo").set_input_files(phone_photo)

    expect(box.get_by_text("Photo saved. It shows in the stock list.")).to_be_visible()
    assert is_loaded(box.get_by_role("img", name="Photo of Tray"))
    expect(box.get_by_role("button", name="Save the photo")).to_be_hidden()
    first = row.locator("img").get_attribute("src")

    box.get_by_label("Change the photo").set_input_files(phone_photo)

    # The list under the box follows.
    expect(row.locator("img")).not_to_have_attribute("src", first)
    assert len(received) == 2
    assert all(is_small(file, phone_photo) for file in received)

    # "Photo saved" is not said of the next file.
    saved = box.get_by_text("Photo saved.")
    expect(saved).to_be_visible()
    box.get_by_label("Change the photo").set_input_files(NO_PHOTO)
    expect(box.get_by_role("alert")).to_contain_text("This file is not a photo we can open.")
    expect(saved).to_have_count(0)


def test_stock_19_a_file_that_is_no_photo_is_refused_before_it_is_sent(owners_page, owner, vessels):
    page = owners_page
    item_with(20, owner.branch, name="Tray", category=vessels)
    sent = sent_by(page)
    page.goto(STOCK)

    for opener, title in (("Tray", "Tray"), ("Add item", "Add an item")):
        page.get_by_role("link", name=opener).press("Enter")
        box = page.get_by_role("dialog", name=title)
        file_box = box.get_by_label("Add a photo")
        file_box.set_input_files(NO_PHOTO)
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

    # It says so under the photo, with the button to send it again, and not at the end of the box.
    notice = page.locator("#not-sent")
    again = box.get_by_role("button", name="Save the photo")
    expect(notice).to_be_in_viewport(ratio=1)
    expect(again).to_be_in_viewport(ratio=1)
    words = box.locator(".photo-line__words").bounding_box()
    assert again.bounding_box()["y"] >= words["y"] + words["height"]
    assert notice.bounding_box()["y"] < box.get_by_text("Rent", exact=True).bounding_box()["y"]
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
