"""The page of a paper in a real browser (docs/rules/papers.md, PAPER-6): a phone shares the file
itself, a laptop downloads it, and both open it to print. On the small paper of
tests/sample_paper.py; the real ones have the same page. What is in the file: tests/test_papers.py.

Safari's engine is an iPhone here, and Chrome's a laptop (conftest.py)."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from apps.users.tests.factories import BusinessDetailsFactory

pytestmark = pytest.mark.usefixtures("sample_paper")

FILE = "**/sample/pdf/"
NAME = "Example Events Sample 0042.pdf"

#: A share menu that keeps what it is given in window.shared, and fails as window.shareAnswers says.
SHARE_MENU = """
window.shared = [];
Object.defineProperty(navigator, "canShare", { value: (data) => Boolean(data.files?.length) });
Object.defineProperty(navigator, "share", { value: async (data) => {
  if (window.shareAnswers) throw new DOMException("", window.shareAnswers);
  const files = data.files.map((file) => [file.name, file.type, file.size > 5000]);
  window.shared.push([Object.keys(data), files]);
} });
"""


@pytest.fixture
def paper(page, sign_in, owner):
    """The sample's page, open in a browser that can share files. It keeps each ask for the file."""
    BusinessDetailsFactory(business=owner.business)
    page.asked = []
    page.on("request", lambda ask: page.asked.append(ask) if "/sample/pdf/" in ask.url else None)
    page.add_init_script(SHARE_MENU)
    sign_in(page.context, owner.user)
    page.goto(reverse("sample"))
    return page


def ways(page):
    """The buttons a person sees, by their words."""
    return [word.strip() for word in page.locator("[data-way]:visible").all_inner_texts()]


def ready(page):
    """Waits until Share is not busy. The first file of a run is slow, as the server loads its
    tools."""
    share = page.get_by_role("button", name="Share")
    expect(share).not_to_have_attribute("aria-busy", "true", timeout=30_000)
    return share


@pytest.mark.only_browser("webkit")
def test_paper_6_a_phone_shares_the_file_itself(paper):
    page = paper
    said = page.locator("[data-paper-said]")
    assert ways(page) == ["Share", "Print"]

    # The file is there before the tap, and goes alone: Safari drops one that comes with words.
    share = ready(page)
    assert len(page.asked) == 1
    share.click()
    expect(said).to_be_empty()
    assert page.evaluate("shared") == [[["files"], [[NAME, "application/pdf", True]]]]
    assert len(page.asked) == 1

    # The person closed the menu: nothing went wrong. Any other failure is said.
    page.evaluate("window.shareAnswers = 'AbortError'")
    share.click()
    expect(said).to_be_empty()
    page.evaluate("window.shareAnswers = 'NotAllowedError'")
    share.click()
    expect(said).to_have_text("Not shared yet. Tap Share again.")
    page.evaluate("window.shareAnswers = undefined")
    share.click()
    expect(said).to_be_empty()
    assert len(page.evaluate("shared")) == 2

    # Six minutes later the paper may have changed, so the file is asked for again.
    page.evaluate("(() => { const later = Date.now() + 360000; Date.now = () => later; })()")
    share.click()
    ready(page)
    page.wait_for_function("() => window.shared.length === 3")
    assert len(page.asked) == 2


@pytest.mark.only_browser("webkit")
def test_paper_6_a_file_that_did_not_come_is_asked_for_again_at_the_tap(paper):
    page = paper
    ready(page)
    page.route(FILE, lambda route: route.abort())
    page.reload()
    said = page.locator("[data-paper-said]")

    ready(page).click()
    expect(said).to_have_text("The file did not come. Try again in a minute.")
    ready(page)

    page.unroute(FILE)
    page.route(FILE, lambda route: route.fulfill(status=500, body="Sorry"))
    ready(page).click()
    expect(said).to_have_text("The file did not come. Try again in a minute.")
    ready(page)

    page.unroute(FILE)
    ready(page).click()
    page.wait_for_function("() => window.shared.length === 1")
    expect(said).to_be_empty()


@pytest.mark.only_browser("webkit")
def test_paper_6_someone_signed_out_is_led_to_sign_in(paper):
    page = paper
    ready(page)
    page.evaluate("(() => { const later = Date.now() + 360000; Date.now = () => later; })()")
    page.context.clear_cookies()

    page.get_by_role("button", name="Share").click()

    page.wait_for_url(re.compile("/sign-in/"))
    assert parse_qs(urlsplit(page.url).query) == {"next": [reverse("sample")]}


@pytest.mark.only_browser("webkit")
def test_paper_6_on_an_iphones_home_screen_share_stands_alone(paper):
    page = paper
    ready(page)
    page.add_init_script("Object.defineProperty(navigator, 'standalone', { value: true });")
    page.reload()

    assert ways(page) == ["Share"]
    ready(page)


@pytest.mark.only_browser("chromium")
def test_paper_6_a_laptop_downloads_the_file_and_opens_it_to_print(paper):
    page = paper
    assert ways(page) == ["Download", "Print"]
    # A paper opened only to be read makes no file.
    assert page.asked == []

    with page.expect_download() as saved:
        page.get_by_role("link", name="Download").click()
    assert saved.value.suggested_filename == NAME
    assert saved.value.path().read_bytes().startswith(b"%PDF-")
    assert urlsplit(page.url).path == reverse("sample")

    # Print opens the file beside the page, so the page stays.
    print_link = page.get_by_role("link", name="Print")
    assert print_link.get_attribute("target") == "_blank"
    answer = page.context.request.get(print_link.get_attribute("href"))
    assert answer.headers["content-type"] == "application/pdf"
    assert answer.headers["content-disposition"] == f'inline; filename="{NAME}"'


@pytest.mark.only_browser("chromium")
def test_paper_6_download_signed_out_shows_sign_in_and_saves_nothing(paper):
    page = paper
    page.context.clear_cookies()

    page.get_by_role("link", name="Download").click()

    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


def test_paper_6_the_file_leaves_with_no_script(plain_page, business):
    BusinessDetailsFactory(business=business)
    plain_page.goto(reverse("sample"))

    assert ways(plain_page) == ["Download", "Print"]


def test_paper_1_the_paper_keeps_its_size_and_scrolls_in_its_own_frame(paper):
    """On every screen it is as wide as the page that prints, in the font of the file."""
    page = paper
    for width in (320, 768, 1280):
        page.set_viewport_size({"width": width, "height": 800})
        sheet = page.locator(".paper").bounding_box()
        # 210 mm, 96 pixels to the inch.
        assert round(sheet["width"]) == 794
        assert page.evaluate("document.documentElement.scrollWidth") == width
    assert page.evaluate("document.fonts.ready.then(() => document.fonts.check('12pt Bill Sans'))")
    # The logo came, from its page.
    assert page.locator(".paper__logo").evaluate("(logo) => logo.naturalWidth") == 200
    if page.asked:
        ready(page)


def test_paper_2_a_print_of_the_page_itself_is_the_paper_alone(paper):
    """With the browser's own menu, light also on a phone that is dark."""
    page = paper
    page.emulate_media(media="print", color_scheme="dark")

    for part in (".kasavu", ".sidebar", ".topbar", ".tabbar", ".page-head"):
        expect(page.locator(part)).to_be_hidden()
    ground = page.evaluate(
        "['body', '.paper-frame', '.paper'].map((part) => "
        "getComputedStyle(document.querySelector(part)).backgroundColor)"
    )
    assert set(ground) == {"rgba(0, 0, 0, 0)"}
    assert page.locator(".paper").evaluate("(paper) => getComputedStyle(paper).color") == (
        "rgb(17, 17, 17)"
    )
    if page.asked:
        page.emulate_media(media="screen")
        ready(page)
