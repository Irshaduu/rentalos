"""Business details in a real browser (docs/rules/papers.md, PAPER-16 to PAPER-18): filled in once,
refused with everything typed still there, and saved once however often the button is tapped."""

import pytest
from django.urls import reverse
from PIL import Image
from playwright.sync_api import expect

from apps.core.tests.photos import file_of, picture_in
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of


@pytest.fixture
def logo():
    """A logo with a clear ground, as Playwright chooses it."""
    picture = Image.new("RGBA", (400, 160), (0, 0, 0, 0))
    picture.paste((20, 60, 200, 255), (100, 40, 300, 120))
    file = file_of(picture, "PNG")
    return {"name": "logo.png", "mimeType": "image/png", "buffer": file.read()}


def test_the_owner_fills_in_the_details_once(owners_page, business, logo, send_twice):
    page = owners_page
    page.goto("/")
    page.locator(".account:visible > summary").click()
    page.get_by_role("link", name="Business details").click()
    expect(page.get_by_role("heading", name="Business details")).to_be_visible()
    expect(page.get_by_text("Not filled in yet")).to_be_visible()

    page.get_by_label("Name on the papers").fill("Sample Rentals")
    page.get_by_label("Address").fill("12 Market Road\nSample Town")
    page.get_by_label("Phone", exact=True).fill("12")
    page.get_by_label("Logo, if any").set_input_files(logo)
    page.get_by_role("button", name="Save").click()

    # Refused: the keyboard stands in the box to put right, and what was typed is there.
    phone = page.get_by_label("Phone", exact=True)
    expect(page.get_by_text("Type one whole number")).to_be_visible()
    expect(phone).to_be_focused()
    expect(page.get_by_label("Address")).to_have_value("12 Market Road\nSample Town")
    expect(page.get_by_text("Choose the logo again.")).to_be_visible()

    phone.fill("90000 00001")
    page.get_by_label("Logo, if any").set_input_files(logo)
    sent = send_twice(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text("Saved. New papers print these details.")).to_be_visible()
    expect(page.get_by_text("Saved by Anjali")).to_be_visible()
    # The picture really came, not only its place.
    shown = page.get_by_role("img", name="The logo on the papers now")
    expect(shown).to_be_visible()
    page.wait_for_function("() => document.querySelector('.logo-now img').naturalWidth === 400")

    assert len(sent) == 1
    saved = BusinessDetails.objects.for_business(business).get()
    assert (saved.address, saved.phone) == ("12 Market Road\nSample Town", "+919000000001")
    # Its clear ground stays clear.
    assert picture_in(saved.logo).getpixel((5, 5))[3] == 0

    page.get_by_text("Print no logo", exact=True).click()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved. New papers print these details.")).to_be_visible()
    expect(shown).to_have_count(0)
    assert not details_of(business).logo


def test_the_details_are_saved_with_no_script(plain_page, business):
    page = plain_page
    page.goto(reverse("users:business_details"))
    page.get_by_label("Address").fill("12 Market Road\nSample Town")
    page.get_by_role("button", name="Save").click()

    expect(page.get_by_text("Saved. New papers print these details.")).to_be_visible()
    assert details_of(business).address == "12 Market Road\nSample Town"
