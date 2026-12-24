"""The sign-in pages, the start page and signing out (docs/rules/sign-in.md).

What a code is and when it works is tested at the services (test_email_codes.py and
test_owner_codes.py). Here: what each page says, and what a browser is told.
"""

import re
import sys
import uuid
from datetime import datetime, timedelta

import pytest
from django.conf import settings
from django.core import mail
from django.core.signals import got_request_exception
from django.utils import timezone
from django.views.debug import ExceptionReporter

from apps.users.models import Role
from apps.users.selectors import next_page, shown_until, wait_ends_at
from apps.users.services import make_phone_code, turn_off
from apps.users.tests.factories import DeveloperFactory, MembershipFactory, SignInCodeFactory

EMAIL = "anjali@example.com"
NOBODY = "nobody@example.com"
SIGN_IN, CODE = "/sign-in/", "/sign-in/code/"
WRONG_LETTERS = "ZZZZ-ZZZZ"
NO_LONGER_WORKS = "That code no longer works. Press Continue to get a new one."
DOES_NOT_WORK = "That code does not work. Check the letters, or ask the Owner for a new one."

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return MembershipFactory(owner=True, user__email=EMAIL)


@pytest.fixture
def clock(monkeypatch):
    """A clock that stands at 2:43 PM and 10 seconds in India, and moves when a test says so."""

    class Clock:
        now = datetime(2026, 12, 24, 14, 43, 10, tzinfo=timezone.get_default_timezone())

        def moves(self, **by):
            self.now += timedelta(**by)

    clock = Clock()
    monkeypatch.setattr(timezone, "now", lambda: clock.now)
    return clock


def types(client, who, **more):
    """Types this in the one box, and follows the answer to its page."""
    return client.post(SIGN_IN, {"who": who, **more}, follow=True)


def types_digits(client, code):
    return client.post(CODE, {"code": code}, follow=True)


def digits_sent():
    return re.match(r"\d{6}", mail.outbox[-1].subject).group()


def wrong_digits():
    return "000000" if digits_sent() != "000000" else "111111"


def key_on(response):
    """The key the sign-in page made for its form."""
    return re.search(r'name="key" value="([^"]+)"', response.text).group(1)


def page_of(response):
    return response.redirect_chain[-1][0] if response.redirect_chain else None


def signed_in_user(client):
    return client.session.get("_auth_user_id")


# ---------------------------------------------------------------------------
# The one box


def test_sign_1_one_page_for_every_role_that_names_none(client):
    html = client.get(SIGN_IN).text

    assert 'name="who"' in html
    assert not [role for role in Role if str(role.label) in html]
    # No other way in: the developer's page is not named here.
    assert "admin" not in html
    assert re.findall(r'<a [^>]*href="([^"]+)"', html) == []


def test_sign_2_nobody_is_asked_for_a_password(client, owner):
    assert 'type="password"' not in client.get(SIGN_IN).text
    assert 'type="password"' not in types(client, EMAIL).text


def test_sign_36_an_email_goes_on_to_its_code_and_a_code_signs_in_at_once(client, owner):
    assert page_of(types(client, EMAIL)) == CODE
    assert signed_in_user(client) is None

    code = SignInCodeFactory()
    types(client, "bcdf ghjk")

    assert signed_in_user(client) == str(code.user.pk)


def test_sign_36_a_code_by_phone_is_typed_in_the_same_box(client, owner):
    code, _record = make_phone_code(EMAIL)

    types(client, code)

    assert signed_in_user(client) == str(owner.user.pk)


def test_an_empty_box_says_what_to_type(client):
    response = types(client, "")

    assert response.status_code == 422
    assert "Type your code, or your email." in response.text


@pytest.mark.parametrize("slip", ["anjali@", "@example.com", "anjali@example", "a b@example.com"])
def test_sign_36_a_slip_in_an_email_is_said_and_counts_nothing(client, owner, slip):
    response = types(client, slip)

    assert response.status_code == 422
    assert "Type the whole email, like name@example.com." in response.text
    assert f'value="{slip}"' in response.text

    # The right email goes on at once.
    assert page_of(types(client, EMAIL)) == CODE
    assert len(mail.outbox) == 1


@pytest.mark.parametrize("address", [SIGN_IN, CODE])
def test_a_sign_in_page_is_never_kept_by_the_browser(client, owner, address):
    types(client, EMAIL)

    assert "no-store" in client.get(address)["Cache-Control"]


# ---------------------------------------------------------------------------
# An Owner's email code


def test_sign_4_every_email_gets_the_same_answer(client, owner):
    MembershipFactory(user__email="biju@example.com")
    MembershipFactory(owner=True, is_active=False, user__email="off@example.com")

    pages = {}
    for email in [EMAIL, NOBODY, "biju@example.com", "off@example.com"]:
        visitor = type(client)()
        response = types(visitor, email)
        assert page_of(response) == CODE
        words = re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', "", response.text)
        pages[email] = words.replace(email, "(email)")

    assert len(set(pages.values())) == 1
    assert "belongs to an Owner, a 6-digit code is on its way." in pages[EMAIL]
    assert [sent.to for sent in mail.outbox] == [[EMAIL]]


def test_sign_5_the_code_signs_the_owner_in_on_the_browser_that_asked(client, owner):
    types(client, EMAIL)
    elsewhere = type(client)()

    # Another browser never asked, so it has no page to type the code on.
    assert page_of(types_digits(elsewhere, digits_sent())) == SIGN_IN

    # A space in the middle, as a mail app may show it.
    code = digits_sent()
    types_digits(client, f"{code[:3]} {code[3:]}")

    assert signed_in_user(client) == str(owner.user.pk)


def test_sign_10_a_browser_that_asks_again_too_soon_is_told_when(client, owner, clock):
    types(client, EMAIL)

    response = types(client, EMAIL)

    # It may ask again at 2:44:10, so 2:45 always works.
    assert page_of(response) == CODE
    assert "You can ask for another after 2:45 PM." in response.text
    assert len(mail.outbox) == 1
    # The code it waits for still works.
    types_digits(client, digits_sent())
    assert signed_in_user(client) == str(owner.user.pk)


def test_sign_10_a_browser_asks_at_most_three_times_an_hour(client, owner, clock):
    for _ask in range(3):
        types(client, EMAIL)
        clock.moves(minutes=2)

    # The first ask was at 2:43:10, so the next may come at 3:43:10.
    assert "You can ask for another after 3:44 PM." in types(client, EMAIL).text
    assert len(mail.outbox) == 3

    clock.moves(minutes=55)
    types(client, EMAIL)
    assert len(mail.outbox) == 4


def test_sign_10_a_browser_asks_at_most_ten_times_a_day(client, owner, clock):
    for _ask in range(10):
        types(client, EMAIL)
        clock.moves(minutes=30)
    assert len(mail.outbox) == 10

    # It is 7:43 PM, and the first ask was at 2:43:10 PM.
    assert "You can ask for another after 2:44 PM tomorrow." in types(client, EMAIL).text
    assert len(mail.outbox) == 10

    clock.moves(hours=19)
    types(client, EMAIL)
    assert len(mail.outbox) == 11


def test_sign_10_the_wait_says_the_same_for_an_email_with_no_owner(client, clock):
    types(client, NOBODY)

    assert "You can ask for another after 2:45 PM." in types(client, NOBODY).text


def test_sign_10_another_email_waits_too_and_stays_in_the_box(client, owner, clock):
    types(client, NOBODY)

    response = types(client, EMAIL)

    assert response.status_code == 422
    assert "You can ask for another after 2:45 PM." in response.text
    assert f'value="{EMAIL}"' in response.text
    assert mail.outbox == []


def test_sign_10_the_owners_own_limit_is_never_told(client, owner, clock):
    # Three asks from three browsers use up the Owner's hour (SIGN-9).
    for _browser in range(3):
        types(type(client)(), EMAIL)
        clock.moves(minutes=2)

    response = types(client, EMAIL)

    assert len(mail.outbox) == 3
    assert "a 6-digit code is on its way." in response.text
    assert "You can ask for another" not in response.text


@pytest.mark.parametrize("email", [EMAIL, NOBODY])
def test_sign_11_each_wrong_code_says_how_many_tries_are_left_for_any_email(client, owner, email):
    types(client, email)
    wrong = wrong_digits() if email == EMAIL else "000000"

    said = [types_digits(client, wrong).text for _try in range(4)]

    assert ["4 tries left." in said[0], "3 tries left." in said[1]] == [True, True]
    assert ["2 tries left." in said[2], "1 try left." in said[3]] == [True, True]
    # The wrong code stays in its box, so one wrong digit can be fixed.
    assert f'value="{wrong}"' in said[3]

    fifth = types_digits(client, wrong)
    assert page_of(fifth) == SIGN_IN
    assert NO_LONGER_WORKS in fifth.text
    assert f'value="{email}"' in fifth.text


@pytest.mark.parametrize("email", [EMAIL, NOBODY])
def test_sign_11_a_newer_ask_in_another_browser_never_tells_who_is_an_owner(
    client, owner, clock, email
):
    types(client, email)
    clock.moves(minutes=2)
    # For an Owner, this ends the code of the first browser (SIGN-8).
    types(type(client)(), email)

    response = types_digits(client, "000000")

    assert response.status_code == 422
    assert "Wrong code. 4 tries left." in response.text


@pytest.mark.parametrize("email", [EMAIL, NOBODY])
def test_sign_11_a_code_that_is_too_old_is_answered_the_same_for_any_email(
    client, owner, clock, email
):
    types(client, email)
    clock.moves(minutes=10)

    assert NO_LONGER_WORKS in types_digits(client, "123456").text


@pytest.mark.parametrize("slip", ["12345", "12345a", "1234567", "\u0661\u0662\u0663456"])
def test_sign_11_a_slip_spends_no_try(client, owner, slip):
    types(client, EMAIL)

    response = types_digits(client, slip)

    assert response.status_code == 422
    assert "The code has 6 digits." in response.text
    assert "4 tries left." in types_digits(client, wrong_digits()).text


def test_sign_12_an_email_that_did_not_go_out_says_so_and_counts_nothing(client, owner, settings):
    works = settings.MAILERS
    settings.MAILERS = {
        "default": {"BACKEND": "apps.users.tests.test_email_codes.BrokenMailer"},
    }

    response = types(client, EMAIL)

    assert page_of(response) == SIGN_IN
    assert "The email did not go out, so there is no code." in response.text
    assert "a code by phone" in response.text
    assert f'value="{EMAIL}"' in response.text

    settings.MAILERS = works
    assert page_of(types(client, EMAIL)) == CODE
    assert len(mail.outbox) == 1


def test_sign_12_a_second_email_that_did_not_go_out_leaves_the_first_code_working(
    client, owner, clock, settings
):
    types(client, EMAIL)
    clock.moves(minutes=2)
    settings.MAILERS = {
        "default": {"BACKEND": "apps.users.tests.test_email_codes.BrokenMailer"},
    }

    response = types(client, EMAIL)

    assert page_of(response) == CODE
    assert "The new email did not go out." in response.text
    types_digits(client, digits_sent())
    assert signed_in_user(client) == str(owner.user.pk)


def test_sign_12_a_code_too_old_is_not_said_to_work_when_the_new_email_fails(
    client, owner, clock, settings
):
    types(client, EMAIL)
    clock.moves(minutes=10)
    settings.MAILERS = {
        "default": {"BACKEND": "apps.users.tests.test_email_codes.BrokenMailer"},
    }

    response = types(client, EMAIL)

    assert page_of(response) == SIGN_IN
    assert "The email did not go out, so there is no code." in response.text


def test_sign_24_a_form_sent_again_after_a_lost_answer_goes_on_with_its_code(client, owner):
    key = key_on(client.get(SIGN_IN))
    types(client, EMAIL, key=key)
    # The answer never came, and the browser's new cookie with it.
    del client.cookies[settings.SESSION_COOKIE_NAME]

    response = types(client, EMAIL, key=key)

    assert "a 6-digit code is on its way." in response.text
    assert len(mail.outbox) == 1
    types_digits(client, digits_sent())
    assert signed_in_user(client) == str(owner.user.pk)


@pytest.mark.parametrize("key", ["", "x", "00000000-0000-4000-8000-000000000000"])
def test_a_key_that_no_page_made_still_gets_a_code(client, owner, key):
    types(client, EMAIL, key=key)
    types_digits(client, digits_sent())

    assert signed_in_user(client) == str(owner.user.pk)


def test_sign_13_the_code_step_never_opens_without_the_email_step(client):
    assert client.get(CODE).url == SIGN_IN
    assert client.post(CODE, {"code": "123456"}).url == SIGN_IN


# ---------------------------------------------------------------------------
# A code of 8 letters


def test_sign_20_a_code_that_does_not_work_gets_one_answer_whatever_the_reason(client):
    SignInCodeFactory(code="BCDFGHJK", used_at=timezone.now())
    SignInCodeFactory(code="CDFGHJKL", ends_at=timezone.now())
    SignInCodeFactory(code="DFGHJKLM", user=MembershipFactory(is_active=False).user)

    for code in ["BCDFGHJK", "CDFGHJKL", "DFGHJKLM", WRONG_LETTERS, "hello"]:
        response = types(type(client)(), code)
        assert response.status_code == 422
        assert DOES_NOT_WORK in response.text


def test_sign_21_five_wrong_codes_on_a_browser_make_it_wait(client, clock):
    right = SignInCodeFactory(created_at=clock.now)
    said = [types(client, WRONG_LETTERS).text for _try in range(5)]

    wait = "Too many wrong codes on this device. Try again after 2:59 PM."
    assert [DOES_NOT_WORK in words for words in said] == [True] * 4 + [False]
    assert wait in said[4]
    # The right code waits too, and is not used up by it.
    assert wait in types(client, "BCDFGHJK").text
    right.refresh_from_db()
    assert right.used_at is None
    # It counts this browser only, and an email still goes on.
    assert page_of(types(client, NOBODY)) == CODE

    clock.moves(minutes=15)
    code = SignInCodeFactory(code="CDFGHJKL", created_at=clock.now)
    types(client, "CDFGHJKL")
    assert signed_in_user(client) == str(code.user.pk)


def test_sign_21_what_cannot_be_a_code_is_a_slip_and_counts_nothing(client):
    for _try in range(6):
        response = types(client, "BCDF-GHJ")

    assert DOES_NOT_WORK in response.text


# ---------------------------------------------------------------------------
# After signing in


@pytest.mark.parametrize("address", [SIGN_IN, f"{SIGN_IN}?next=/users/", CODE])
def test_sign_26_someone_signed_in_goes_to_the_start_page(client, owner, address):
    client.force_login(owner.user)

    assert client.get(address).url == "/"
    assert client.post(address, {"who": NOBODY}).url == "/"


def test_sign_27_a_person_goes_to_the_page_they_first_asked_for(client, owner):
    asked = client.get("/users/", follow=True)
    held = re.search(r'name="next" value="([^"]*)"', asked.text).group(1)

    # It is kept while the Owner waits for the email.
    types(client, EMAIL, next=held)
    response = types_digits(client, digits_sent())

    assert held == "/users/"
    assert page_of(response) == "/users/"


def test_sign_27_a_code_of_letters_opens_the_page_first_asked_for_too(client):
    SignInCodeFactory()

    response = types(client, "BCDFGHJK", next="/users/")

    assert response.redirect_chain[0][0] == "/users/"


def test_sign_27_the_page_asked_for_is_kept_when_a_code_stops_working(client, owner):
    types(client, EMAIL, next="/users/")

    for _try in range(5):
        response = types_digits(client, wrong_digits())

    assert page_of(response) == SIGN_IN
    assert 'name="next" value="/users/"' in response.text


def test_sign_27_with_no_page_asked_for_it_is_the_start_page(client):
    code = SignInCodeFactory()

    response = types(client, "BCDFGHJK")

    assert response.redirect_chain[0][0] == "/"
    # So a code sent to the wrong person shows at once.
    assert f"You are signed in as {code.user.shown_name()}." in response.text


@pytest.mark.parametrize(
    "asked",
    [
        "https://elsewhere.example/",
        "//elsewhere.example/",
        "/\\elsewhere.example/",
        "javascript:alert(1)",
        "users/",
        "/" + "a" * 500,
    ],
)
def test_sign_27_a_page_of_another_site_is_never_opened(client, rf, asked):
    SignInCodeFactory()

    assert next_page(rf.get(SIGN_IN), asked) == ""
    assert types(client, "BCDFGHJK", next=asked).redirect_chain[0][0] == "/"


@pytest.mark.parametrize(
    "asked",
    [
        # Back, after signing out, asks for that page again.
        "/sign-out/",
        "/sign-out",
        "/sign-out/?a=1#b",
        "/./sign-out/",
        "/%73ign-out/",
        "/users/../sign-out/",
        "/users/%2e%2e/sign-out/",
        "/users\\..\\sign-out/",
    ],
)
def test_sign_27_signing_in_never_opens_the_sign_out_page(rf, asked):
    assert next_page(rf.get(SIGN_IN), asked) == ""


@pytest.mark.parametrize("asked", ["/stock/?q=sign-out", "/stock/?q=/sign-out/", "/sign-outs/"])
def test_sign_27_a_page_that_only_names_the_sign_out_page_is_opened(rf, asked):
    assert next_page(rf.get(SIGN_IN), asked) == asked


def test_sign_28_the_sign_in_page_says_what_was_not_saved(client):
    response = client.post("/users/", follow=True)

    assert page_of(response).startswith(SIGN_IN)
    assert "your last change was not saved" in response.text


def test_signing_in_leaves_nothing_of_it_in_the_session(client, owner):
    types(client, WRONG_LETTERS)
    types(client, EMAIL)
    types_digits(client, digits_sent())

    assert not [key for key in client.session.keys() if key.startswith("sign_in")]


def test_a_code_of_letters_is_never_kept_in_the_session(client):
    types(client, WRONG_LETTERS)

    assert "ZZZZ" not in str(dict(client.session))


# ---------------------------------------------------------------------------
# An error report never shows a code (SIGN-23)


def broken(*args, **kwargs):
    raise RuntimeError("It broke.")


@pytest.fixture
def report_of(client):
    """What the report of the error that this POST ends in shows: each function on the way with
    its values, and what was sent."""
    client.raise_request_exception = False
    reports = []

    def write(sender, request, **kwargs):
        report = ExceptionReporter(request, *sys.exc_info()).get_traceback_data()
        shown = [(frame["function"], frame["vars"]) for frame in report["frames"]]
        reports.append(str([shown, report["filtered_POST_items"]]))

    def post(address, typed=None):
        got_request_exception.connect(write)
        try:
            assert client.post(address, typed).status_code == 500
        finally:
            got_request_exception.disconnect(write)
        return reports[-1]

    return post


def test_sign_23_an_error_while_a_code_of_letters_is_typed_never_shows_it(report_of, monkeypatch):
    monkeypatch.setattr("apps.users.views.authenticate", broken)

    report = report_of(SIGN_IN, {"who": "BCDF-GHJK"})

    assert "_with_letter_code" in report
    assert "BCDF" not in report


def test_sign_23_an_error_while_6_digits_are_typed_never_shows_them(
    client, owner, report_of, monkeypatch
):
    types(client, EMAIL)
    monkeypatch.setattr("apps.users.views.authenticate", broken)

    report = report_of(CODE, {"code": "482915"})

    assert "sign_in_code" in report
    # With its quotes, because an object's address in a report may hold any digits.
    assert "'482915'" not in report


def test_sign_23_an_error_while_a_made_code_is_shown_never_shows_it(client, report_of, monkeypatch):
    owner = MembershipFactory(owner=True)
    person = MembershipFactory(business=owner.business)
    client.force_login(owner.user)
    monkeypatch.setattr("apps.users.services.secrets.choice", lambda letters: "B")
    monkeypatch.setattr("apps.users.views.render_box", broken)

    report = report_of(f"/users/{person.pk}/code/{uuid.uuid7()}/")

    assert "make_code" in report
    assert "BBBB" not in report


# ---------------------------------------------------------------------------
# When a wait ends


def test_a_wait_ends_when_the_oldest_try_no_longer_counts(clock):
    minutes_ago = [clock.now - timedelta(minutes=minutes) for minutes in [14, 9, 3, 1]]

    assert wait_ends_at(minutes_ago, 5, timedelta(minutes=15)) is None
    assert wait_ends_at(minutes_ago, 4, timedelta(minutes=15)) == clock.now + timedelta(minutes=1)
    # Two must leave before fewer than three are left.
    assert wait_ends_at(minutes_ago, 3, timedelta(minutes=15)) == clock.now + timedelta(minutes=6)


def test_a_wait_is_said_in_whole_minutes_that_always_work(clock):
    assert shown_until(clock.now).strftime("%H:%M:%S") == "14:44:00"
    assert shown_until(clock.now.replace(second=0)).strftime("%H:%M:%S") == "14:43:00"


# ---------------------------------------------------------------------------
# The start page, and signing out


@pytest.mark.parametrize(
    ("role", "words"),
    [(Role.OWNER, "a new code from your email"), (Role.OFFICE_STAFF, "a new code from the Owner")],
)
def test_sign_30_sign_out_asks_first_and_says_a_new_code_is_needed(client, role, words):
    client.force_login(MembershipFactory(role=role).user)

    html = client.get("/sign-out/").text

    assert "Sign out of this device?" in html
    assert words in html


def test_sign_31_opening_the_address_signs_nobody_out(client):
    client.force_login(MembershipFactory().user)

    client.get("/sign-out/")

    assert signed_in_user(client)


def test_sign_32_after_signing_out_the_sign_in_page_shows(client):
    client.force_login(MembershipFactory().user)

    response = client.post("/sign-out/")

    assert response.url == settings.LOGIN_URL
    assert signed_in_user(client) is None


def test_sign_32_the_next_person_never_reads_a_notice_that_nobody_saw(client):
    owner = MembershipFactory(owner=True)
    person = MembershipFactory(business=owner.business)
    client.force_login(owner.user)
    # Saved, and the page that says so never came, as on a weak signal.
    client.post(f"/users/{person.pk}/turn-off/")

    signed_out = client.post("/sign-out/", follow=True)

    assert page_of(signed_out) == SIGN_IN
    assert "is turned off" not in signed_out.text


def test_sign_33_a_person_who_is_turned_off_leaves_no_notice_either(client):
    owner = MembershipFactory(owner=True)
    other = MembershipFactory(owner=True, business=owner.business)
    person = MembershipFactory(business=owner.business)
    client.force_login(other.user)
    client.post(f"/users/{person.pk}/turn-off/")
    turn_off(owner.business, other.pk, by=owner.user)

    signed_out = client.get("/users/", follow=True)

    assert page_of(signed_out).startswith(SIGN_IN)
    assert "is turned off" not in signed_out.text


@pytest.mark.parametrize("method", ["get", "post"])
def test_sign_32_signing_out_when_signed_out_already_just_shows_the_sign_in_page(client, method):
    # Like Sign out pressed in a second tab. Nothing was lost, so nothing is said.
    response = getattr(client, method)("/sign-out/", follow=True)

    assert page_of(response) == SIGN_IN
    assert "not saved" not in response.text


def test_sign_34_the_developer_gets_no_page_of_a_business(client):
    client.force_login(DeveloperFactory())

    assert client.get("/").status_code == 403
