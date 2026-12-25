"""How a form is sent, in a real browser (static/js/busy.js; docs/DESIGN.md, Weak signal): a second
tap sends nothing, and with no internet nothing is sent and nothing typed is lost. On a page, and
in a box, whose form htmx sends."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from apps.users.models import Membership, SignInCode
from apps.users.tests.factories import MembershipFactory

USERS = reverse("users:users")
SIGN_IN = reverse("users:sign_in")

#: What a page asks before it sends (config/health.py), and how long it waits for the answer:
#: ANSWER_LIMIT of static/js/busy.js, in milliseconds.
HEALTH = "**/health/"
ANSWER_LIMIT = 6000


def not_sent(page):
    return page.locator("#not-sent")


def is_on_top(notice):
    """Whether a tap in the middle of the notice lands on it."""
    return notice.evaluate(
        """notice => {
          const { x, y, width, height } = notice.getBoundingClientRect();
          return notice.contains(document.elementFromPoint(x + width / 2, y + height / 2));
        }"""
    )


@pytest.fixture
def new_person(owners_page):
    """The box for a new person, filled in, and its button."""
    owners_page.goto(USERS)
    owners_page.get_by_role("link", name="Add a user").click()
    box = owners_page.get_by_role("dialog", name="Add a user")
    box.get_by_label("Name").fill("Suresh")
    box.get_by_text("Office Staff").click()
    return box, box.get_by_role("button", name="Add a user")


def people_called(name):
    return Membership.objects.filter(user__first_name=name).count()


def test_sign_24_a_second_tap_sends_no_second_email(page, owner, send_twice, mailoutbox):
    page.goto(SIGN_IN)
    page.get_by_role("textbox").fill(owner.user.email)

    send_twice(page, page.get_by_role("button", name="Continue"))

    expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
    assert len(mailoutbox) == 1


def test_a_second_tap_in_a_box_sends_nothing(owners_page, business, new_person, send_twice):
    page, (_, add) = owners_page, new_person

    send_twice(page, add)
    expect(page.get_by_text("Suresh is added.")).to_be_visible()
    assert people_called("Suresh") == 1

    # An answer that stays in the box frees its button.
    person = MembershipFactory(business=business)
    page.goto(USERS)
    page.get_by_role("link", name=person.user.first_name).click()
    sent = send_twice(page, page.get_by_role("button", name="Make a sign-in code"))
    expect(page.locator("#code")).to_be_visible()
    # htmx sends a second one only after the first answer. Half a second makes sure that none goes.
    page.wait_for_timeout(500)
    assert len(sent) == 1
    assert SignInCode.objects.count() == 1


def test_with_no_internet_the_page_stays_with_what_was_typed(page, owner, mailoutbox):
    page.goto(SIGN_IN)
    who, go_on = page.get_by_role("textbox"), page.get_by_role("button", name="Continue")
    who.fill(owner.user.email)

    page.context.set_offline(True)
    go_on.click()

    expect(not_sent(page)).to_contain_text("No internet, or it is too slow.")
    assert is_on_top(not_sent(page))
    expect(who).to_have_value(owner.user.email)
    expect(page.locator('[aria-busy="true"]')).to_have_count(0)
    not_sent(page).get_by_role("button", name="Close").click()
    expect(not_sent(page)).to_be_hidden()
    assert not mailoutbox

    page.context.set_offline(False)
    go_on.click()
    expect(page.get_by_role("heading", name="Check your email")).to_be_visible()


def test_with_no_answer_in_time_a_box_says_not_saved_and_stays_open(owners_page, new_person):
    page, (box, add) = owners_page, new_person
    page.clock.install()

    # The Wi-Fi is on, and nothing answers.
    page.route(HEALTH, lambda route: None)
    with page.expect_request(HEALTH):
        add.click()
    expect(add).to_have_attribute("aria-busy", "true")
    page.clock.fast_forward(ANSWER_LIMIT)

    # The notice stands in the box, under its button.
    notice = box.locator("#not-sent")
    expect(notice).to_contain_text("Not saved: no internet, or it is too slow.")
    expect(notice).to_be_in_viewport()
    assert is_on_top(notice)
    expect(add).not_to_have_attribute("aria-busy", "true")
    expect(box.get_by_label("Name")).to_have_value("Suresh")

    # The site answers, and says that it cannot work.
    page.unroute(HEALTH)
    page.route(HEALTH, lambda route: route.fulfill(status=503, body="{}"))
    add.click()
    expect(notice).to_contain_text("Not saved: something went wrong on our side.")
    assert not people_called("Suresh")

    page.unroute(HEALTH)
    add.click()
    expect(page.get_by_text("Suresh is added.")).to_be_visible()


def test_a_box_closed_while_the_site_is_asked_sends_nothing(owners_page, new_person):
    page, (box, add) = owners_page, new_person
    held, sent = [], []
    page.route(HEALTH, lambda route: held.append(route))
    page.on("request", lambda request: sent.append(request) if request.method == "POST" else None)
    with page.expect_request(HEALTH):
        add.click()

    box.get_by_role("link", name="Close").click()
    expect(box).to_be_hidden()
    with page.expect_response(HEALTH):
        held[0].continue_()

    # A send would leave at once. Half a second makes sure that none does.
    page.wait_for_timeout(500)
    assert not sent
    expect(page.locator("form[data-sending]")).to_have_count(0)


def test_a_save_that_was_kept_and_answered_with_an_error_is_not_called_not_saved(
    owners_page, new_person
):
    """The server can fail just after a save. Somebody who reads "Not saved" then types it again."""
    page, (box, add) = owners_page, new_person

    def save_and_fail(route):
        if route.request.method != "POST":
            return route.fallback()
        route.fetch()
        page.context.clear_cookies(name="messages")
        return route.fulfill(status=500, body="It broke.")

    page.route("**/users/new/**", save_and_fail)
    add.click()
    notice = box.locator("#not-sent")
    expect(notice).to_contain_text("it may be saved already")
    expect(notice).not_to_contain_text("Not saved")
    assert people_called("Suresh") == 1

    # The same button again is safe, as the notice says.
    page.unroute("**/users/new/**")
    add.click()
    expect(page.get_by_text("Suresh is added.")).to_be_visible()
    assert people_called("Suresh") == 1


def test_an_answer_lost_on_its_way_says_so_and_the_next_tap_saves_no_second_person(
    owners_page, new_person
):
    page, (box, add) = owners_page, new_person

    def lose_the_answer(route):
        if route.request.method != "POST":
            return route.fallback()
        route.fetch()
        # The words for the next page came with that answer, so they are lost too.
        page.context.clear_cookies(name="messages")
        return route.abort()

    page.route("**/users/new/**", lose_the_answer)
    add.click()
    # Nobody can say that it was not saved.
    expect(box.locator("#not-sent")).to_contain_text(
        "The internet went away before the answer came, so it may be saved already."
    )
    assert people_called("Suresh") == 1

    page.unroute("**/users/new/**")
    add.click()
    expect(page.get_by_text("Suresh is added.")).to_be_visible()
    assert people_called("Suresh") == 1
