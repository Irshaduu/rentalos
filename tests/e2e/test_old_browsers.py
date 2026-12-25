"""What a person sees on an older phone or laptop (docs/DESIGN.md, Devices and their users). The
engines here are today's, so each test takes away what an older one does not have. The real old
ones were tried by hand, over a whole booking (ADR-0025)."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from PIL import ExifTags, Image
from playwright.sync_api import expect
from test_papers import SHARE_MENU, ready
from test_sign_in import SIGN_IN, digits_in, heading, types
from test_stock import fill_item

from apps.businesses.tests.factories import GodownFactory
from apps.core.tests.photos import file_of, picture_in
from apps.stock.models import ItemPhoto
from apps.stock.services import make_categories
from apps.users.tests.factories import BusinessDetailsFactory

#: An iPhone 6s, 7 or first SE stays at iOS 15, which has none of the first three. A photo asked for
#: in words it does not know is refused, and any other comes lying on its side. Here only a corner
#: of it comes, so a test sees which file was sent.
IOS_15 = """
delete HTMLFormElement.prototype.requestSubmit;
delete AbortSignal.timeout;
delete HTMLElement.prototype.showPopover;
const make = window.createImageBitmap;
window.createImageBitmap = async (file, asked) => {
  if (asked) throw new TypeError("Type error");
  return make.call(window, file, 0, 0, 8, 8);
};
"""


def reads_without(page, unknown):
    """Gives the page its styles with these words changed into ones that no browser knows. So it
    reads them as a browser does that is too old for the words."""

    def serve(route):
        answer = route.fetch()
        text = answer.text()
        for word, nonsense in unknown.items():
            text = text.replace(word, nonsense)
        route.fulfill(response=answer, body=text)

    page.route("**/*.css", serve)


def test_a_phone_that_stays_at_ios_15_signs_in_and_saves_an_item_with_its_photo(
    page, owner, mailoutbox
):
    held_upright = Image.Exif()
    held_upright[ExifTags.Base.Orientation] = 6
    scene = file_of(Image.new("RGB", (1600, 1200), "red"), exif=held_upright)
    photo = {"name": "photo.jpg", "mimeType": "image/jpeg", "buffer": scene.read()}
    GodownFactory(branch=owner.branch)
    make_categories(owner.business)
    page.add_init_script(IOS_15)
    page.goto(SIGN_IN)
    types(page, owner.user.email)
    expect(heading(page, "Check your email")).to_be_visible()
    page.get_by_label("The code").fill(digits_in(mailoutbox[-1]))
    page.keyboard.press("Enter")
    expect(page.get_by_text("No booked events from today on.")).to_be_visible()

    page.goto(reverse("stock:stock"))
    page.get_by_role("link", name="Add item").first.click()
    box = page.get_by_role("dialog", name="Add an item")
    fill_item(box, "Water jug")
    box.get_by_label("Add a photo").set_input_files(photo)
    box.get_by_role("button", name="Save item").click()
    expect(page.get_by_text("Water jug").first).to_be_visible()
    expect(box).to_be_hidden()
    kept = ItemPhoto.objects.for_business(owner.business).get(item__name="Water jug")
    # The whole photo went, and the server turned it.
    assert picture_in(kept.big).size == (900, 1200)

    # With no signal the notice still comes, and the button is free again.
    page.goto(reverse("users:sign_out"))
    page.context.set_offline(True)
    page.get_by_role("button", name="Sign out").click()
    expect(page.locator("#not-sent")).to_be_visible()
    page.context.set_offline(False)
    page.get_by_role("button", name="Sign out").click()
    expect(heading(page, "Sign in")).to_be_visible()


@pytest.mark.only_browser("webkit")
@pytest.mark.usefixtures("sample_paper")
def test_paper_6_a_phone_that_stays_at_ios_15_shares_a_paper(owners_page, owner):
    page = owners_page
    BusinessDetailsFactory(business=owner.business)
    page.add_init_script(IOS_15 + SHARE_MENU)
    page.goto(reverse("sample"))

    ready(page).click()
    page.wait_for_function("() => window.shared.length === 1")


def test_a_phone_that_does_not_know_our_newest_styles_is_light_and_its_box_fits(
    owners_page, office, dish
):
    """An Android 6 phone stays at Chrome 106, and an iPhone 8 at iOS 16. The phone is dark here."""
    page = owners_page
    page.set_viewport_size({"width": 375, "height": 500})
    page.emulate_media(color_scheme="dark")
    reads_without(page, {"light-dark(": "light-dusk(", "dvh": "dvx"})
    page.goto(reverse("stock:stock"))
    look = "(part) => { const { backgroundColor, color } = getComputedStyle(part);"
    look += " return [backgroundColor, color]; }"
    assert page.locator("body").evaluate(look) == ["rgb(244, 244, 241)", "rgb(23, 24, 27)"]

    page.get_by_role("link", name="Chafing dish").click()
    box = page.get_by_role("dialog", name="Chafing dish")
    expect(box).to_be_visible()
    page.wait_for_function("() => document.getAnimations().every((one) => !one.pending)")
    assert box.evaluate(look) == ["rgb(255, 255, 255)", "rgb(23, 24, 27)"]
    # Its top, with the way to close it, never stands above the screen.
    assert box.evaluate("(part) => part.scrollHeight > part.clientHeight")
    expect(box.get_by_role("link", name="Close")).to_be_in_viewport()


def test_a_tap_on_the_notice_lands_on_it_where_the_browser_has_no_popover(
    owners_page, office, dish
):
    """An iPhone 8 stays at iOS 16. A tap on Close opened the event whose card stood under it."""
    page = owners_page
    page.set_viewport_size({"width": 375, "height": 600})
    page.add_init_script("delete HTMLElement.prototype.showPopover;")
    for days in range(1, 6):
        first_day = timezone.localdate() + timedelta(days=days)
        office.booked({dish: 1}, first_day=first_day, now=timezone.now())
    page.goto(reverse("home:home"))
    cards = page.locator(".event")
    # The card in the middle stands under the notice.
    cards.nth(2).evaluate("(card) => window.scrollBy(0, card.getBoundingClientRect().top - 40)")
    page.context.set_offline(True)
    card = cards.nth(2).bounding_box()
    page.mouse.click(card["x"] + card["width"] / 2, card["y"] + card["height"] - 20)

    notice = page.locator("#not-sent")
    expect(notice).to_be_visible()
    notice.get_by_role("button", name="Close").click(timeout=3000)
    expect(notice).to_be_hidden()


@pytest.mark.parametrize(
    "unknown", [{"@layer": "@older"}, {":has(a)": ":had(a)"}], ids=["no layers", "no :has()"]
)
def test_a_browser_that_is_too_old_says_so_in_place_of_the_page(page, transactional_db, unknown):
    words = page.get_by_text("This browser is too old for RentalOS.")
    page.goto(SIGN_IN)
    page.wait_for_load_state()
    expect(words).to_be_hidden()

    reads_without(page, unknown)
    page.reload()
    expect(words).to_be_visible()
    # Alone on the screen: nothing of the page can be seen or tapped.
    for x, y in ((5, 5), (190, 330), (380, 600)):
        at = "([x, y]) => document.elementFromPoint(x, y).closest('.too-old') !== null"
        assert page.evaluate(at, [x, y])
