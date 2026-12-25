"""What only some people meet, and the walk over every page does not see (docs/DESIGN.md,
Accessibility): the keyboard alone in a window at 400% zoom, Windows' high contrast, more space
between the letters, a sign that needs its contrast, and a very big amount on the narrowest phone.

Chrome's engine only: Windows' high contrast is there alone, and the rest does not depend on it.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from apps.bills.tests.conftest import Till
from apps.customers.tests.factories import CustomerFactory

pytestmark = pytest.mark.only_browser("chromium")

DAY = timedelta(days=1)
PHONE = {"width": 375, "height": 800}
#: A window of 1280 by 1024 at 400%, and one of 1366 by 650 at 300%.
ZOOMED = ({"width": 320, "height": 256}, {"width": 455, "height": 216})

#: Of what has the keyboard: how a person would look for it, and whether any part of it can be seen.
#: None when the keyboard left the page.
WHERE_THE_KEYBOARD_IS = """() => {
  const one = document.activeElement;
  if (!one || one === document.body) return null;
  const { left, top, width, height } = one.getBoundingClientRect();
  const parts = [one, ...(one.labels ?? [])];
  const steps = [0.1, 0.3, 0.5, 0.7, 0.9];
  const isSeen = steps.some((across) => steps.some((down) => {
    const hit = document.elementFromPoint(left + width * across, top + height * down);
    return hit !== null && parts.some((part) => part.contains(hit));
  }));
  return { name: one.name || one.getAttribute("aria-label") || one.textContent.trim(), isSeen };
}"""

#: More space, as a person may set it (WCAG 1.4.12). Our strict rules (CSP) refuse a <style>.
MORE_SPACE = """() => {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(`
    * { line-height: 1.5 !important; letter-spacing: 0.12em !important;
        word-spacing: 0.16em !important; }
    p { margin-bottom: 2em !important; }`);
  document.adoptedStyleSheets = [sheet];
}"""

#: What is wider than its place: the page itself, or words that their own place cuts off. The name
#: in the phone's top bar is cut on purpose: the whole one is the heading under it. The words that
#: only a screen reader gets have no place at all.
CUT_OFF = """() => [...document.querySelectorAll("html, body *")]
  .filter((one) => one.checkVisibility() && one.scrollWidth > one.clientWidth + 1
    && !one.matches(".topbar__title, .sr-only, .skip-link, .chips, .ledger__word, .ledger__unit")
    && (one === document.documentElement || getComputedStyle(one).overflowX === "hidden"))
  .map((one) => `${one.tagName} ${one.className} ${one.scrollWidth} in ${one.clientWidth}`)"""


@pytest.fixture
def till(owner):
    return Till(branch=owner.branch)


@pytest.fixture
def dish(till):
    return till.item(500, name="Chafing dish", rent=Decimal("250.00"))


@pytest.fixture
def pearl(till):
    return CustomerFactory(business=till.business, name="Pearl Events")


@pytest.fixture
def trip(till, pearl):
    """A booking that leaves and comes back so many days from now."""
    now = timezone.now()

    def make(pieces, leaves, back, **more):
        made = now + (min(leaves, 0) - 1) * DAY
        times = (now + leaves * DAY, now + back * DAY)
        return till.trip(pieces, *times, now=made, **{"customer": pearl} | more)

    return make


@pytest.fixture
def out(till, dish, trip):
    """A load that is back today and not counted yet, with a second line."""
    booking = trip({dish: 40, till.item(90, name="Tray"): 30}, -2, 1)
    till.leaves(booking, now=booking.loading_at)
    return booking


@pytest.fixture
def counted(till, dish, trip):
    booking = trip({dish: 8}, -3, -1)
    till.leaves(booking, now=booking.loading_at)
    till.counted(booking, now=booking.back_at)
    return booking


def address(name, *of):
    return reverse(name, args=[getattr(one, "pk", one) for one in of])


def test_at_400_percent_zoom_the_keyboard_is_never_behind_a_bar(
    owners_page, out, counted, trip, dish
):
    page = owners_page
    later = trip({dish: 5}, 3, 5)
    hidden = []
    for window in ZOOMED:
        page.set_viewport_size(window)
        for form in (
            address("bookings:new_estimate", uuid.uuid7()),
            address("bookings:edit", later),
            address("godown:return_check", out),
            address("bills:final_bill", counted),
        ):
            page.goto(form)
            stops = 0
            while (stop := _next_stop(page)) and stops < 90:
                stops += 1
                if not stop["isSeen"]:
                    hidden.append((window["width"], form, stop["name"]))
            # The walk went through the page, and did not end at its top.
            assert stops > 8, form
    assert hidden == []


def _next_stop(page):
    page.keyboard.press("Tab")
    return page.evaluate(WHERE_THE_KEYBOARD_IS)


def looks(one):
    """The colours that say what is picked."""
    return one.evaluate(
        "one => { const { color, backgroundColor } = getComputedStyle(one);"
        " return `${color} on ${backgroundColor}`; }"
    )


@pytest.mark.parametrize("look", ["light", "dark"])
def test_in_high_contrast_what_is_picked_can_be_seen(owners_page, out, dish, look):
    page = owners_page
    page.set_viewport_size(PHONE)
    page.emulate_media(forced_colors="active", color_scheme=look, reduced_motion="reduce")
    # The system's own colours for what is picked, and for what is not.
    page.goto(reverse("bookings:bookings"))
    picked, plain = (
        page.evaluate(
            "([words, behind]) => { const one = document.createElement('p');"
            " one.style.cssText ="
            " `forced-color-adjust: none; color: ${words}; background: ${behind}`;"
            " document.body.append(one); const { color, backgroundColor } = getComputedStyle(one);"
            " one.remove(); return `${color} on ${backgroundColor}`; }",
            colours,
        )
        for colours in (["HighlightText", "Highlight"], ["CanvasText", "Canvas"])
    )
    assert picked != plain

    def only(one, *others):
        assert looks(one) == picked
        assert picked not in [looks(other) for other in others]

    # The chips of a list.
    chips = page.locator(".chips__one")
    only(page.locator('.chips__one[aria-current="true"]'), chips.last)

    # How a payment was made: UPI is picked from the start.
    page.goto(address("bills:add_payment", out, uuid.uuid7()))
    ways = page.locator(".choices__one")
    upi, cash = ways.filter(has_text="UPI").first, ways.filter(has_text="Cash").first
    only(upi, cash)
    cash.click()
    only(cash, upi)

    # The reasons of a count.
    page.goto(address("stock:count", dish, uuid.uuid7()))
    add, take = page.locator(".choices__one").all()
    only(add, take)
    take.click()
    only(take, add)

    # A line of the return check: also the red answer.
    page.goto(address("godown:return_check", out))
    all_back, differs = page.locator(".count__ways").first.locator("label").all()
    assert picked not in (looks(all_back), looks(differs))
    all_back.click()
    only(all_back, differs)
    differs.click()
    only(differs, all_back)

    # The day that is picked on Availability has an edge, and no other day.
    page.goto(reverse("home:availability"))
    edges = page.locator(".calendar__day").evaluate_all(
        "days => days.filter((day) => parseFloat(getComputedStyle(day).borderTopWidth) > 0).length"
    )
    assert edges == 1


def test_with_more_space_between_the_letters_nothing_is_cut_off(
    owners_page, out, counted, trip, dish
):
    page = owners_page
    later = trip({dish: 5}, 3, 5)
    problems = []
    for name in (
        reverse("home:home"),
        reverse("home:availability"),
        reverse("home:overview"),
        reverse("bookings:bookings"),
        address("bookings:booking", later),
        address("bookings:edit", later),
        address("godown:return_check", out),
        address("bills:final_bill", counted),
        reverse("bills:accounts"),
        reverse("stock:stock"),
    ):
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 800})
            page.goto(name)
            page.evaluate(MORE_SPACE)
            problems += [f"{name}, {width}: {found}" for found in page.evaluate(CUT_OFF)]
    assert problems == []


def test_the_marks_of_the_steps_stand_out_from_their_card(owners_page, out):
    """At least 3 to 1, as WCAG 1.4.11 asks for a sign that matters."""
    page = owners_page
    page.route(
        "**/accessibility.js",
        lambda route: route.fulfill(
            path=Path(__file__).with_name("accessibility.js"), content_type="text/javascript"
        ),
    )
    for look in ("light", "dark"):
        page.emulate_media(color_scheme=look, reduced_motion="reduce")
        page.goto(address("bookings:booking", out))
        marks = page.locator(".steps__one:is([class*='--']) .steps__dot")
        # Done: Estimate and Booked. Now: Out. Next: Back.
        expect(marks).to_have_count(4)
        for mark in marks.all():
            contrast = mark.evaluate(
                """async (mark) => {
                  const { ratio } = await import("/accessibility.js");
                  const parts = (colour) => colour.match(/[\\d.]+/g).map(Number);
                  const card = getComputedStyle(mark.closest(".card")).backgroundColor;
                  return ratio(parts(getComputedStyle(mark).borderTopColor), parts(card));
                }"""
            )
            assert contrast >= 3, look


def test_a_very_big_rent_never_lies_over_the_name(owners_page, till, trip):
    page = owners_page
    long = CustomerFactory(business=till.business, name="Internationalevent Management " * 3)
    dear = till.item(9999, rent=Decimal("9999.59"))
    booking = trip({dear: 9999}, -3, -1, customer=long)
    till.leaves(booking, now=booking.loading_at)
    till.counted(booking, now=booking.back_at)
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(reverse("bills:accounts"))

    row = page.get_by_role("region", name="Final bills to make").get_by_role("link")
    expect(row).to_contain_text("9,99,85,900.41")
    lie_over = row.evaluate(
        """(row) => {
          const lines = (name) => {
            const all = document.createRange();
            all.selectNodeContents(row.querySelector(name));
            return [...all.getClientRects()];
          };
          return lines(".ledger__main").some((one) => lines(".ledger__money").some((other) =>
            one.right > other.left && other.right > one.left
              && one.bottom > other.top && other.bottom > one.top));
        }"""
    )
    assert not lie_over
