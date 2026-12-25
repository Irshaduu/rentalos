"""The box over a page, in a real browser (static/js/box.js; docs/DESIGN.md, Boxes): it opens and
closes over its page, a refused form comes back inside it, and with no JavaScript the same work is
done on plain pages."""

import re

from django.contrib.sessions.models import Session
from django.urls import reverse
from playwright.sync_api import expect

from apps.users.models import Membership, Role
from apps.users.tests.factories import MembershipFactory

USERS = reverse("users:users")

#: Stands in for the device's share list and its clipboard, which a test cannot read. Each keeps
#: what it was given.
WAYS_OUT = """
window.given = {};
const pretend = (name, value) =>
  Object.defineProperty(navigator, name, { configurable: true, value });
pretend("share", async ({ text }) => { window.given.share = text; });
pretend("clipboard", { writeText: async (text) => { window.given.copy = text; } });
"""


def test_a_box_opens_over_its_page_and_closes_in_every_way(owners_page):
    page = owners_page
    page.goto(USERS)
    opener = page.get_by_role("link", name="Add a user")
    box = page.get_by_role("dialog", name="Add a user")

    def close_button():
        box.get_by_role("link", name="Close").click()

    def escape():
        page.keyboard.press("Escape")

    def the_shade():
        # The top left corner: beside the box on a laptop, and above it on a phone.
        page.mouse.click(5, 5)

    for close in (close_button, escape, the_shade):
        opener.click()
        expect(box).to_be_visible()
        # A tap in the box itself never closes it.
        box.get_by_role("heading").click()
        expect(box).to_be_visible()
        close()
        expect(box).to_be_hidden()
        # The person never left the page.
        expect(page).to_have_url(re.compile(f"{USERS}$"))


def test_with_less_motion_an_open_box_turns_dark_at_once(owners_page):
    page = owners_page

    def turn(look):
        page.emulate_media(color_scheme=look, reduced_motion="reduce")

    def open_box(look):
        turn(look)
        page.goto(USERS)
        page.get_by_role("link", name="Add a user").click()

    def colours():
        return page.get_by_role("dialog", name="Add a user").evaluate(
            "box => [...box.querySelectorAll('*')].map((one) => getComputedStyle(one).color)"
        )

    open_box("dark")
    dark = colours()
    open_box("light")
    assert colours() != dark
    turn("dark")

    # Every word at once. Not one element after another, with words dark on dark meanwhile.
    assert colours() == dark


def test_a_refused_form_comes_back_in_its_box_with_what_was_typed(owners_page):
    page = owners_page
    page.goto(USERS)
    page.get_by_role("link", name="Add a user").click()
    box = page.get_by_role("dialog", name="Add a user")
    email = box.get_by_label("Their own email")
    # Only an Owner has an email here, so its box waits for that role.
    expect(email).to_be_hidden()
    box.get_by_label("Name").fill("Meera")
    box.get_by_text("Owner", exact=True).click()
    email.fill("meera@")
    box.get_by_role("button", name="Add a user").click()

    expect(box.get_by_text("Type the whole email, like name@example.com.")).to_be_visible()
    expect(email).to_be_focused()
    expect(box.get_by_label("Name")).to_have_value("Meera")

    # Another role hides the box again, and what is half typed in it is never refused.
    box.get_by_text("Accountant").click()
    expect(email).to_be_hidden()
    box.get_by_role("button", name="Add a user").click()
    expect(page.get_by_text("Meera is added.")).to_be_visible()
    meera = Membership.objects.get(user__first_name="Meera")
    assert (meera.role, meera.user.email) == (Role.ACCOUNTANT, "")


def test_sign_29_a_box_asked_for_after_the_session_ended_opens_the_sign_in_page(owners_page):
    page = owners_page
    page.goto(USERS)
    Session.objects.all().delete()

    page.get_by_role("link", name="Add a user").click()

    # The whole page, not a part of it, and the way back is the list.
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator("input[name=next]")).to_have_value(USERS)


def test_sign_18_the_code_is_sent_or_copied_with_its_words(owners_page, business):
    page = owners_page
    page.add_init_script(WAYS_OUT)
    person = MembershipFactory(business=business)
    page.goto(USERS)
    page.get_by_role("link", name=person.user.first_name).click()
    page.get_by_role("button", name="Make a sign-in code").click()
    code = page.locator("#code").inner_text()

    page.get_by_role("button", name="Copy it").click()
    expect(page.get_by_text("Copied. Paste it in a message.")).to_be_visible()
    page.get_by_role("button", name="Send it").click()

    page.wait_for_function("window.given.share")
    given = page.evaluate("window.given")
    assert given["share"] == given["copy"]
    assert f"Your sign-in code is {code}." in given["copy"]


def test_with_no_javascript_the_same_work_is_done_on_plain_pages(plain_page):
    page = plain_page

    def goes_on(button_or_link):
        with page.expect_navigation():
            button_or_link.click()

    page.goto(USERS)
    goes_on(page.get_by_role("link", name="Add a user"))
    page.get_by_label("Name").fill("Suresh")
    page.get_by_text("Office Staff").click()
    goes_on(page.get_by_role("button", name="Add a user"))
    expect(page.get_by_text("Suresh is added.")).to_be_visible()
    goes_on(page.get_by_role("button", name="Make a sign-in code"))
    expect(page.locator("#code")).to_have_text(re.compile(r"^[A-Z]{4}-[A-Z]{4}$"))
    goes_on(page.get_by_role("link", name="Close"))
    expect(page.get_by_role("heading", name="Users")).to_be_visible()


def test_the_keyboard_stays_in_a_box_when_another_one_takes_its_place(owners_page, dish):
    """It goes to the title of the new box, so a screen reader reads out that the box changed."""
    page = owners_page
    page.goto(reverse("stock:stock"))

    def in_the_box(title):
        expect(page.get_by_role("dialog").get_by_role("heading", name=title)).to_be_focused()

    def follow(words):
        page.get_by_role("dialog").get_by_role("link", name=words).press("Enter")

    page.get_by_role("link", name=dish.name).press("Enter")
    # A box that opens over its page has the keyboard on its first button, as always.
    expect(page.get_by_role("dialog").get_by_role("link", name="Close")).to_be_focused()
    follow("Change the count")
    in_the_box("Change the count")
    follow("Back")
    in_the_box(dish.name)
    follow("Edit the item")
    in_the_box("Edit the item")
    # Saved: the first box again.
    page.get_by_role("dialog").get_by_label("Name").fill("Copper dish")
    page.keyboard.press("Enter")
    in_the_box("Copper dish")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_be_hidden()
