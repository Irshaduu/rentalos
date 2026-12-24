"""The Loading Sheet and the delivery list in a real browser (docs/rules/godown.md, GODOWN-5;
docs/rules/papers.md, PAPER-6): only a tap prints the sheet, each way it leaves keeps one print, and
a sheet that changed asks for a new one. What every paper shares: test_papers.py.

Safari's engine is an iPhone here, and Chrome's a laptop (conftest.py)."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect
from test_papers import SHARE_MENU, ready, ways

from apps.bookings.services import Edit
from apps.customers.tests.factories import CustomerFactory
from apps.godown.models import SheetPrint
from apps.godown.tests.conftest import Yard
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

NOT_RIGHT = "The Loading Sheet is not right any more."


@pytest.fixture
def yard(owner):
    return Yard(branch=owner.branch)


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Chafing dish")


@pytest.fixture
def booking(yard, dish):
    """A load that leaves tonight."""
    tonight = timezone.localtime().replace(hour=23, minute=59, second=0, microsecond=0)
    made = timezone.now() - timedelta(days=1)
    customer = CustomerFactory(business=yard.business, name="Pearl Events")
    return yard.trip({dish: 8}, tonight, tonight + timedelta(days=2), now=made, customer=customer)


@pytest.fixture
def godown_page(page, sign_in, yard):
    """A page with the Godown Manager signed in, in a browser that can share files."""
    person = MembershipFactory(branch=yard.branch, role=Role.GODOWN_MANAGER)
    sign_in(page.context, person.user)
    page.add_init_script(SHARE_MENU)
    return page


def copies(yard):
    """The number of each print that was kept."""
    kept = SheetPrint.objects.for_business(yard.business)
    return list(kept.order_by("made_at", "pk").values_list("copy", flat=True))


def up_to_date(page, yard):
    """Waits until the page knows of the last print, so its next tap is a print of its own."""
    last = SheetPrint.objects.for_business(yard.business).order_by("made_at", "pk").last()
    form = page.locator("form[data-last-print]")
    expect(form).to_have_attribute("data-last-print", str(last.pk))


def print_it(page):
    """A tap on Print: the file comes in a tab beside the page, which stays. That tab is closed
    again, because what a browser shows in it is no page of ours."""

    def is_the_file(answer):
        return "/godown/prints/" in answer.url and answer.status == 200

    context = page.context
    with (
        context.expect_page() as opened,
        context.expect_event("response", is_the_file, timeout=30_000) as came,
    ):
        page.get_by_role("button", name="Print", exact=True).click()
    assert came.value.headers["content-type"] == "application/pdf"
    opened.value.close()


def test_godown_5_a_sheet_that_changed_is_printed_again(godown_page, yard, dish, booking):
    page = godown_page
    page.goto(reverse("bookings:booking", args=[booking.pk]))
    page.get_by_role("link", name="Loading Sheet").click()
    expect(page.get_by_role("article", name="Loading Sheet, as printed")).to_be_visible()
    assert copies(yard) == []

    button = page.get_by_role("button", name="Print", exact=True)
    print_it(page)
    assert copies(yard) == [1]
    # The page never left, so its button is free again for another try.
    expect(button).not_to_have_attribute("aria-busy", "true")
    # It says so by itself, and its next tap is a print of its own.
    expect(page.get_by_text("Nothing on it changed since.")).to_be_visible()
    print_it(page)
    assert copies(yard) == [1, 1]

    # The office changes it, and every place says so.
    yard.change(booking, now=None, pieces={dish.pk: Edit(8, 9)})
    page.goto(reverse("godown:godown"))
    today = page.get_by_role("region", name="today")
    expect(today.get_by_text("Print the Loading Sheet again")).to_be_visible()
    today.get_by_role("link", name="Pearl Events").click()
    expect(page.get_by_text(NOT_RIGHT)).to_be_visible()
    page.get_by_role("link", name="Mark Out").click()
    box = page.get_by_role("dialog", name="Mark Out")
    expect(box.get_by_text("Print it again, as Copy 2.")).to_be_visible()
    box.get_by_role("link", name="Loading Sheet").click()
    page.wait_for_url("**/loading-sheet/")
    expect(page.get_by_text(f"Booking {booking.number}, Copy 2")).to_be_visible()
    print_it(page)
    assert copies(yard) == [1, 1, 2]
    # Nobody who comes back to this page prints it once more.
    expect(page.get_by_text("Nothing on it changed since.")).to_be_visible()
    expect(page.get_by_text(NOT_RIGHT)).to_be_hidden()

    # Marked Out from the sheet itself.
    page.get_by_role("link", name="Mark Out").click()
    expect(box).to_be_visible()
    expect(box.get_by_text(NOT_RIGHT)).to_be_hidden()
    box.get_by_role("button", name="Yes, everything loaded").click()
    expect(page.get_by_text("It is Out, with 9 pieces.")).to_be_visible()
    expect(page.get_by_text(NOT_RIGHT)).to_be_hidden()

    page.get_by_role("link", name="Delivery list").click()
    delivery = page.get_by_role("article", name="The delivery list, as printed")
    expect(delivery.get_by_role("row", name="Pieces in all 9")).to_be_visible()


@pytest.mark.only_browser("webkit")
def test_paper_6_a_phone_makes_the_sheet_only_at_the_tap_and_shares_it(
    godown_page, yard, dish, booking
):
    page = godown_page
    page.goto(reverse("godown:loading_sheet", args=[booking.pk]))
    assert ways(page) == ["Share", "Print"]
    share = ready(page)
    page.wait_for_load_state("networkidle")
    assert copies(yard) == []

    share.click()
    page.wait_for_function("() => window.shared.length === 1", timeout=30_000)
    name = f"Pearl Events Loading Sheet {booking.number}.pdf"
    assert page.evaluate("shared[0]") == [["files"], [[name, "application/pdf", True]]]
    assert copies(yard) == [1]

    # Changed, and the page is still open from before: the new sheet goes, and not the old one.
    yard.change(booking, now=None, pieces={dish.pk: Edit(8, 9)})
    share.click()
    page.wait_for_function("() => window.shared.length === 2", timeout=30_000)
    name = f"Pearl Events Loading Sheet {booking.number} Copy 2.pdf"
    assert page.evaluate("shared[1][1][0][0]") == name
    assert copies(yard) == [1, 2]
    up_to_date(page, yard)

    # The person closed the share menu, and the sheet changed before the next tap.
    page.evaluate("window.shareAnswers = 'AbortError'")
    share.click()
    ready(page)
    assert copies(yard) == [1, 2, 2]
    up_to_date(page, yard)
    page.evaluate("window.shareAnswers = undefined")
    yard.change(booking, now=None, pieces={dish.pk: Edit(9, 7)})
    ready(page).click()
    page.wait_for_function("() => window.shared.length === 3", timeout=30_000)
    name = f"Pearl Events Loading Sheet {booking.number} Copy 3.pdf"
    assert page.evaluate("shared[2][1][0][0]") == name
    assert copies(yard) == [1, 2, 2, 3]

    # It left meanwhile, so there is no sheet: the booking says so.
    yard.leaves(booking, now=None)
    share.click()
    page.wait_for_url(f"**{reverse('bookings:booking', args=[booking.pk])}")


@pytest.mark.only_browser("chromium")
def test_paper_6_a_laptop_downloads_the_sheet_and_keeps_one_print(
    godown_page, yard, booking, send_twice
):
    page = godown_page
    page.goto(reverse("godown:loading_sheet", args=[booking.pk]))
    assert ways(page) == ["Download", "Print"]

    with page.expect_download(timeout=30_000) as saved:
        sent = send_twice(page, page.get_by_role("button", name="Download"))
    assert saved.value.suggested_filename == f"Pearl Events Loading Sheet {booking.number}.pdf"
    assert saved.value.path().read_bytes().startswith(b"%PDF-")
    assert len(sent) == 1
    assert copies(yard) == [1]
    assert page.url.endswith("/loading-sheet/")


@pytest.mark.only_browser("chromium")
def test_godown_5_the_browsers_own_print_is_not_the_sheet(godown_page, yard, booking):
    """It keeps no print, so a line comes out that says which button to use."""
    page = godown_page
    page.goto(reverse("godown:loading_sheet", args=[booking.pk]))
    paper = page.get_by_role("article", name="Loading Sheet, as printed")
    line = page.get_by_text("Print the Loading Sheet with the Print button on its page.")
    expect(paper).to_be_visible()
    expect(line).to_be_hidden()

    page.emulate_media(media="print")

    expect(line).to_be_visible()
    expect(paper).to_be_hidden()


def test_with_no_internet_the_sheet_is_not_printed_and_the_page_stays(godown_page, yard, booking):
    page = godown_page
    page.goto(reverse("godown:loading_sheet", args=[booking.pk]))
    page.wait_for_load_state("networkidle")

    page.context.set_offline(True)
    page.get_by_role("button", name="Print", exact=True).click()

    expect(page.locator("#not-sent")).to_be_visible()
    assert len(page.context.pages) == 1
    page.context.set_offline(False)
    print_it(page)
    assert copies(yard) == [1]


def test_with_no_script_the_sheet_is_printed_and_downloaded(plain_page, yard, booking):
    page = plain_page
    page.goto(reverse("godown:loading_sheet", args=[booking.pk]))

    assert ways(page) == ["Download", "Print"]
    print_it(page)
    assert copies(yard) == [1]
