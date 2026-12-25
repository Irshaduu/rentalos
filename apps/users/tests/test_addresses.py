"""The limit on sign-in tries for each internet address (SIGN-21, apps/users/addresses.py)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from runpy import run_path

import pytest
from django.conf import settings as project
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.cache import cache
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.users import addresses
from apps.users.addresses import count_try, tries_end_at
from apps.users.tests.factories import MembershipFactory, SignInCodeFactory
from config.settings import base

HEADER = "CF-Connecting-IP"
#: Made-up addresses, from the blocks that are kept for examples.
OFFICE, STRANGER = "192.0.2.10", "198.51.100.20"
#: The number of the rule, typed here, so another one in the code is seen.
TRIES = 20
WAIT = "Too many tries to sign in from this internet connection. Try again after 2:45 PM."
DOES_NOT_WORK = "That code does not work."


@pytest.fixture(autouse=True)
def with_a_limit(settings):
    settings.CLIENT_IP_HEADER = HEADER
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def clock(monkeypatch):
    """It stands at 2:43 PM in India, and moves when a test says so."""

    class Clock:
        now = datetime(2026, 12, 24, 14, 43, 10, tzinfo=timezone.get_default_timezone())

    monkeypatch.setattr(timezone, "now", lambda: Clock.now)
    return Clock


def from_(address, **headers):
    return RequestFactory().post("/sign-in/", headers={HEADER: address, **headers})


def spend(address, tries=TRIES):
    for _try in range(tries):
        count_try(from_(address))


def types(who, address, client=None):
    """Types this in the one box, in a new browser unless one is given."""
    return (client or Client()).post(
        "/sign-in/", {"who": who}, headers={HEADER: address}, follow=True
    )


# ---------------------------------------------------------------------------
# What is counted


def test_sign_21_an_address_waits_after_its_tries_and_no_other_one_does(clock):
    spend(STRANGER, TRIES - 1)
    assert tries_end_at(from_(STRANGER)) is None

    spend(STRANGER, 1)
    assert tries_end_at(from_(STRANGER)) == clock.now.replace(minute=45, second=0)
    assert tries_end_at(from_(OFFICE)) is None

    clock.now += timedelta(minutes=2)
    assert tries_end_at(from_(STRANGER)) is None


def test_sign_21_tries_at_one_moment_are_all_counted(clock):
    with ThreadPoolExecutor(8) as people:
        list(people.map(lambda _try: spend(STRANGER, 1), range(TRIES - 1)))
    assert tries_end_at(from_(STRANGER)) is None

    spend(STRANGER, 1)
    assert tries_end_at(from_(STRANGER)) is not None


def test_sign_21_one_home_is_one_address(clock):
    """A home or a phone may take a new address of its own block for each try."""
    for number in range(TRIES):
        count_try(from_(f"2001:db8:0:1::{number:x}"))

    assert tries_end_at(from_("2001:db8:0:1:ffff::1")) is not None
    assert tries_end_at(from_("2001:db8:0:2::1")) is None


def test_sign_21_an_address_written_in_two_ways_is_one(clock):
    spend(f"::ffff:{STRANGER}")

    assert tries_end_at(from_(STRANGER)) is not None


# ---------------------------------------------------------------------------
# Where the address is read


def test_sign_21_with_no_setting_there_is_no_limit(settings, clock):
    settings.CLIENT_IP_HEADER = ""
    spend(STRANGER)

    assert tries_end_at(from_(STRANGER)) is None


def test_sign_21_the_shared_settings_name_no_header():
    """Not even on the laptop, where nothing stands in front that writes one."""
    assert base.CLIENT_IP_HEADER == ""


def test_sign_21_only_the_named_header_counts(clock):
    """A visitor writes any other one."""
    for number in range(TRIES):
        count_try(from_(STRANGER, **{"X-Forwarded-For": f"203.0.113.{number}"}))

    assert tries_end_at(from_(STRANGER, **{"X-Forwarded-For": "203.0.113.99"})) is not None
    assert tries_end_at(from_(OFFICE, **{"X-Forwarded-For": STRANGER})) is None


@pytest.mark.parametrize("said", ["", "unknown", f"{STRANGER}, {OFFICE}"])
def test_sign_21_with_no_address_in_it_nobody_waits_and_the_log_says_so(said, clock, caplog):
    """One count for everybody would let a stranger keep all of them out."""
    spend(said)

    assert tries_end_at(from_(said)) is None
    assert f"{HEADER} holds no address" in caplog.text
    # What came in the header is never written.
    assert STRANGER not in caplog.text


# ---------------------------------------------------------------------------
# On the sign-in page


@pytest.mark.django_db
def test_sign_21_wrong_codes_in_ever_new_browsers_end_in_a_wait(clock):
    right = SignInCodeFactory(created_at=clock.now)
    said = [types("ZZZZ-ZZZZ", STRANGER).text for _try in range(TRIES)]

    assert [WAIT in words for words in said] == [False] * (TRIES - 1) + [True]
    assert DOES_NOT_WORK in said[TRIES - 2]
    # The right code waits too, and is not used up by it.
    assert WAIT in types("BCDFGHJK", STRANGER).text
    right.refresh_from_db()
    assert right.used_at is None
    # At another address it works.
    client = Client()
    types("BCDFGHJK", OFFICE, client)
    assert client.session["_auth_user_id"] == str(right.user.pk)


@pytest.mark.django_db
def test_sign_21_asks_for_a_code_by_email_count_for_the_address_too(clock):
    email = "anjali@example.com"
    MembershipFactory(owner=True, user__email=email)
    for number in range(TRIES):
        types(f"nobody{number}@example.com", STRANGER)

    # An Owner and somebody else read the same, and nothing goes out.
    for who in (email, "nobody@example.com"):
        assert WAIT in types(who, STRANGER).text
    assert mail.outbox == []
    assert WAIT not in types(email, OFFICE).text
    assert len(mail.outbox) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["nobody@example.com", "ZZZZ-ZZZZ"])
def test_sign_41_an_address_that_must_wait_leaves_no_session(clock, who):
    """A stranger who keeps no cookie would else fill the database, one row with each send."""
    for _try in range(TRIES):
        types(who, STRANGER)
    left = Session.objects.count()

    response = types(who, STRANGER)

    assert WAIT in response.text
    assert f'value="{who}"' in response.text
    assert Session.objects.count() == left


@pytest.mark.django_db
def test_sign_21_a_slip_counts_nothing_for_the_address(clock):
    for _try in range(TRIES + 1):
        words = types("BCDF-GHJ", STRANGER).text

    assert DOES_NOT_WORK in words


# ---------------------------------------------------------------------------
# The proof on staging (tests/image/try_address_limit.py)


@pytest.fixture
def proof(live_server, settings):
    """Runs it against this app. By number, because Windows looks for "localhost" for 2 seconds each
    time."""
    settings.ALLOWED_HOSTS = ["127.0.0.1"]
    main = run_path(str(project.BASE_DIR / "tests/image/try_address_limit.py"))["main"]
    return lambda: main(live_server.url.replace("localhost", "127.0.0.1"))


@pytest.mark.django_db(transaction=True)
def test_sign_21_the_proof_asks_for_a_second_connection(proof, monkeypatch, capsys):
    """A proxy that writes one address for everybody passes the first half too."""
    monkeypatch.setattr(addresses, "_address_of", lambda request: STRANGER)

    proof()

    said = capsys.readouterr().out
    assert "Good: after" in said
    assert "from another connection" in said


@pytest.mark.django_db(transaction=True)
def test_sign_21_the_proof_fails_where_a_visitor_writes_the_header(proof):
    with pytest.raises(SystemExit, match="No wait after"):
        proof()
