"""Signing in and out in a real browser (docs/rules/sign-in.md): an Owner with the code from their
email, and a person with a code that an Owner made."""

import re

from django.conf import settings
from django.urls import reverse
from playwright.sync_api import expect

USERS = reverse("users:users")
SIGN_IN = reverse("users:sign_in")
SIGN_OUT = reverse("users:sign_out")

#: SEND_LIMIT of static/js/busy.js, in milliseconds.
SEND_LIMIT = 15000


def heading(page, words):
    return page.get_by_role("heading", name=words, exact=True)


def digits_in(mail):
    """The 6 digits, from the email's subject line (SIGN-6)."""
    return re.search(r"\d{6}", mail.subject).group()


def types(page, who):
    """Types a code or an email in the one box of the sign-in page (SIGN-36)."""
    page.get_by_label("Your code, or your email").fill(who)
    page.get_by_role("button", name="Continue").click()


def test_sign_2_28_30_an_owner_signs_in_with_the_emailed_code_and_signs_out(
    page, owner, mailoutbox
):
    page.goto(USERS)
    expect(heading(page, "Sign in")).to_be_visible()
    types(page, owner.user.email)
    expect(heading(page, "Check your email")).to_be_visible()
    page.get_by_label("The code").fill(digits_in(mailoutbox[-1]))
    page.get_by_role("button", name="Sign in").click()

    # The page they first asked for (SIGN-28).
    expect(heading(page, "Users")).to_be_visible()
    expect(page.get_by_text("You are signed in as Anjali.")).to_be_visible()

    # The account menu opens with a tap, and closes with Escape or a tap beside it.
    # A phone and a laptop each have their own, and only the stylesheet hides one: until it is
    # there, both count as visible. So the whole page is waited for.
    page.wait_for_load_state()
    toggle = page.locator(".account > summary:visible")
    way_out = page.get_by_role("link", name="Sign out")
    toggle.click()
    expect(way_out).to_be_visible()
    page.keyboard.press("Escape")
    expect(way_out).to_be_hidden()
    toggle.click()
    page.get_by_role("main").click(position={"x": 5, "y": 5})
    expect(way_out).to_be_hidden()

    toggle.click()
    way_out.click()
    expect(heading(page, "Sign out of this device?")).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    expect(heading(page, "Sign in")).to_be_visible()
    page.goto(USERS)
    expect(heading(page, "Sign in")).to_be_visible()


def test_sign_15_17_33_a_code_lets_one_device_in_and_turn_off_signs_it_out(
    owners_page, new_context
):
    page = owners_page
    page.goto(USERS)
    page.get_by_role("link", name="Add a user").click()
    page.get_by_label("Name").fill("Suresh")
    page.get_by_role("dialog").get_by_text("Office Staff").click()
    page.get_by_role("button", name="Add a user").click()
    # His own page opens, where his first code is made (SIGN-37).
    expect(page.get_by_text("Suresh is added.")).to_be_visible()
    page.get_by_role("button", name="Make a sign-in code").click()
    code = page.locator("#code").inner_text()

    phone = new_context().new_page()
    phone.goto(SIGN_IN)
    # As people type it: small letters, and a space for the dash (SIGN-16).
    types(phone, code.lower().replace("-", " "))
    expect(phone.get_by_text("You are signed in as Suresh.")).to_be_visible()

    # It worked once. A second device gets the one answer, and what it typed stays (SIGN-20).
    other = new_context().new_page()
    other.goto(SIGN_IN)
    types(other, code)
    expect(other.get_by_text("That code does not work.")).to_be_visible()
    expect(other.get_by_label("Your code, or your email")).to_have_value(code)

    page.goto(USERS)
    page.get_by_role("link", name="Suresh").click()
    page.get_by_role("link", name="Turn off").click()
    expect(heading(page, "Turn off Suresh?")).to_be_visible()
    page.get_by_role("button", name="Turn off").click()
    expect(page.get_by_text("Suresh is turned off.")).to_be_visible()
    phone.reload()
    expect(heading(phone, "Sign in")).to_be_visible()


def test_sign_32_sign_out_in_two_tabs_gives_no_warning(owners_page):
    first, second = owners_page, owners_page.context.new_page()
    for tab in (first, second):
        tab.goto(SIGN_OUT)
    for tab in (first, second):
        tab.get_by_role("button", name="Sign out").click()
        expect(heading(tab, "Sign in")).to_be_visible()
        expect(tab.locator(".main__notice")).to_have_count(0)


def test_sign_24_the_form_sent_again_after_a_lost_answer_sends_one_email(page, owner, mailoutbox):
    page.clock.install()
    page.goto(SIGN_IN)

    def lose_the_answer(route):
        """The site gets the form and answers, and nothing of the answer reaches the browser."""
        if route.request.method != "POST":
            return route.fallback()
        route.fetch(max_redirects=0)
        page.context.clear_cookies(name=settings.SESSION_COOKIE_NAME)
        return route.fulfill(status=204)

    page.route(f"**{SIGN_IN}", lose_the_answer)
    button = page.get_by_role("button", name="Continue")
    with page.expect_response(lambda response: response.request.method == "POST"):
        types(page, owner.user.email)
    page.unroute(f"**{SIGN_IN}")
    assert len(mailoutbox) == 1
    # Its button is never dead: after a while it is free again.
    expect(button).to_have_attribute("aria-busy", "true")
    page.clock.fast_forward(SEND_LIMIT)
    expect(button).not_to_have_attribute("aria-busy", "true")
    button.click()

    expect(heading(page, "Check your email")).to_be_visible()
    page.get_by_label("The code").fill(digits_in(mailoutbox[0]))
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_text("You are signed in as Anjali.")).to_be_visible()
    assert len(mailoutbox) == 1
