"""The page of a paper in a real browser (docs/rules/papers.md, PAPER-6): a phone shares the file
itself, a laptop downloads it, and both open it to print. On the small paper of
tests/sample_paper.py; the real ones have the same page. What is in the file: tests/test_papers.py.
At the end two real ones: the estimate, with the day it was sent (BOOK-11), and the Missing & Damage
bill, which waits for its prices (GODOWN-22).

Safari's engine is an iPhone here, and Chrome's a laptop (conftest.py)."""

import re
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bookings.tests.conftest import Office
from apps.customers.tests.factories import CustomerFactory
from apps.godown.tests.conftest import Yard
from apps.users.models import Role
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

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
    # And back to the paper after it: a file opens no page, so the sign-in page would stay.
    assert parse_qs(urlsplit(page.url).query) == {"next": [reverse("sample")]}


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


# ---------------------------------------------------------------------------
# The estimate


@pytest.fixture
def office(owner):
    BusinessDetailsFactory(business=owner.business)
    return Office(branch=owner.branch)


@pytest.fixture
def estimate(office):
    pearl = CustomerFactory(business=office.business, name="Pearl Events")
    day = timezone.localdate() + timedelta(days=20)
    return office.make({office.item(10): 4}, first_day=day, now=None, customer=pearl)


@pytest.fixture
def its_page(owners_page, estimate):
    """The estimate's paper, opened from the booking's page, in a browser that can share files. It
    keeps the status of each answer to a send of this page."""
    page = owners_page
    page.add_init_script(SHARE_MENU)
    page.told = []
    page.on(
        "response",
        lambda answer: page.told.append(answer.status) if answer.request.method == "POST" else None,
    )
    page.goto(reverse("bookings:booking", args=[estimate.pk]))
    page.get_by_role("link", name="Send the estimate").click()
    expect(page.get_by_role("heading", name="Send the estimate")).to_be_visible()
    return page


@pytest.mark.only_browser("webkit")
def test_book_11_on_a_phone_the_first_share_is_the_day_it_was_sent(its_page, office, estimate):
    page = its_page
    share = ready(page)
    # The file is there already, and nobody has sent anything.
    assert office.saved(estimate).sent_on is None

    # The internet is gone. The file is on the phone, so it still goes, and a later tap says so.
    page.context.set_offline(True)
    share.click()
    page.wait_for_function("() => window.shared.length === 1")
    page.context.set_offline(False)
    assert office.saved(estimate).sent_on is None

    # The tap itself counts, also when the person then closes the share menu: no phone says for sure
    # what became of the file.
    page.evaluate("window.shareAnswers = 'AbortError'")
    with page.expect_response(lambda answer: answer.request.method == "POST"):
        share.click()
    assert office.saved(estimate).sent_on == timezone.localdate()
    page.evaluate("window.shareAnswers = undefined")

    # Said once: another share asks the server nothing.
    share.click()
    page.wait_for_function("() => window.shared.length === 2")
    name = f"Pearl Events Estimate {estimate.number}.pdf"
    assert page.evaluate("shared[1]") == [["files"], [[name, "application/pdf", True]]]
    page.reload()
    ready(page)
    expect(page.get_by_text("first sent on")).to_be_visible()
    assert page.told == [204]


@pytest.mark.only_browser("chromium")
def test_book_11_on_a_laptop_a_download_is_the_day_it_was_sent(its_page, office, estimate):
    page = its_page
    assert office.saved(estimate).sent_on is None

    with page.expect_download() as saved:
        page.get_by_role("link", name="Download").click()

    assert saved.value.suggested_filename == f"Pearl Events Estimate {estimate.number}.pdf"
    # Kept once the file is made, and the file is here.
    assert saved.value.path().read_bytes().startswith(b"%PDF-")
    assert office.saved(estimate).sent_on == timezone.localdate()


def test_book_11_print_counts_with_no_script_too(plain_page, office, estimate):
    plain_page.goto(reverse("bookings:estimate_paper", args=[estimate.pk]))

    address = plain_page.get_by_role("link", name="Print").get_attribute("href")
    answer = plain_page.context.request.get(address)

    assert answer.headers["content-type"] == "application/pdf"
    assert office.saved(estimate).sent_on == timezone.localdate()


# ---------------------------------------------------------------------------
# The Missing & Damage bill


def test_godown_22_the_bill_goes_to_the_customer_once_its_last_price_is_typed(
    page, sign_in, owner, browser_name
):
    """The Accountant types what one fountain costs, and the bill leaves: from an iPhone with Share,
    from a laptop with Download."""
    BusinessDetailsFactory(business=owner.business)
    yard = Yard(branch=owner.branch)
    now = timezone.now()
    fountain = {"name": "Fountain", "lender": "Lotus Group", "pieces": 1, "rent": Decimal(2500)}
    booking = yard.trip(
        {yard.item(20, name="Chafing dish", purchase_price=Decimal(3200)): 8},
        now - timedelta(days=1),
        now + timedelta(days=1),
        now=now - timedelta(days=2),
        customer=CustomerFactory(business=yard.business, name="Pearl Events"),
        borrowed={uuid.uuid7(): fountain},
    )
    yard.leaves(booking, now=now - timedelta(days=1))
    yard.counted(booking, {"Chafing dish": (6, 0), "Fountain": (0, 0)}, now=now)
    person = MembershipFactory(branch=yard.branch, role=Role.ACCOUNTANT)
    sign_in(page.context, person.user)
    page.add_init_script(SHARE_MENU)
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    gone = page.get_by_role("region", name="Missing and broken")
    send = gone.get_by_role("link", name="Send the bill")
    expect(gone.get_by_text("No price yet: Fountain, borrowed.")).to_be_visible()
    expect(send).to_have_count(0)

    gone.get_by_role("link", name="Type what one costs").click()
    box = page.get_by_role("dialog", name="Price of a borrowed piece")
    box.get_by_role("textbox").fill("9000")
    box.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved. One Fountain costs ₹9,000.")).to_be_visible()
    send.click()

    expect(page.get_by_role("heading", name="Missing & Damage bill")).to_be_visible()
    expect(page.locator(".paper .paper__total")).to_contain_text("15,400.00")
    name = f"Pearl Events Missing and Damage {booking.number}.pdf"
    if browser_name == "webkit":
        ready(page).click()
        page.wait_for_function("() => window.shared.length === 1")
        assert page.evaluate("shared") == [[["files"], [[name, "application/pdf", True]]]]
    else:
        with page.expect_download() as saved:
            page.get_by_role("link", name="Download").click()
        assert saved.value.suggested_filename == name
        assert saved.value.path().read_bytes().startswith(b"%PDF-")
