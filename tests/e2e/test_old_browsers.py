"""What a person sees on an older phone or laptop (docs/DESIGN.md, Devices and their users). The
engines here are today's, so each test takes away what an older one does not have. The real old
ones were tried by hand, over a whole booking (ADR-0025)."""

from django.urls import reverse
from playwright.sync_api import expect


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
