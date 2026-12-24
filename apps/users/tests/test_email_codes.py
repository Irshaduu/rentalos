"""An Owner's code by email (apps/users/services.py, SIGN-4 to SIGN-14).

The words of the pages, and what a browser is told, are tested with the sign-in pages.
"""

import hashlib
import re
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import authenticate
from django.core import mail
from django.core.mail.backends.base import BaseEmailBackend

from apps.core.tests.at_once import at_once
from apps.users.models import CodeKind, Role, SignInCode
from apps.users.selectors import owner_by_email, tries_left
from apps.users.services import (
    CodeNotSent,
    check_email_code,
    code_hash,
    make_phone_code,
    send_sign_in_code,
    turn_off,
    turn_on,
)
from apps.users.tests.factories import MembershipFactory

EMAIL = "anjali@example.com"

pytestmark = pytest.mark.django_db


class BrokenMailer(BaseEmailBackend):
    """A mail service that is down."""

    def send_messages(self, email_messages):
        raise OSError(f"No answer while sending to {EMAIL}.")


class SilentMailer(BaseEmailBackend):
    """A mail service that says it sent nothing, with no error."""

    def send_messages(self, email_messages):
        return 0


@pytest.fixture
def owner():
    return MembershipFactory(owner=True, user__email=EMAIL)


def code_in_last_email():
    return re.fullmatch(r"(\d{6}) is your sign-in code", mail.outbox[-1].subject).group(1)


def made_minutes_ago(record, minutes):
    record.created_at -= timedelta(minutes=minutes)
    record.ends_at -= timedelta(minutes=minutes)
    record.save()


def another(code):
    return "000000" if code != "000000" else "111111"


def test_sign_6_the_code_stands_first_in_the_subject_line(owner):
    record = send_sign_in_code(EMAIL)

    code = mail.outbox[-1].subject.split()[0]
    assert code_hash(code) == record.code_hash


def test_sign_4_only_an_owner_who_is_turned_on_gets_a_code(owner):
    accountant = MembershipFactory(role=Role.ACCOUNTANT, user__email="biju@example.com").user
    turned_off = MembershipFactory(owner=True, is_active=False).user
    off_in_the_admin = MembershipFactory(owner=True, user__is_active=False).user

    for email in [accountant.email, turned_off.email, off_in_the_admin.email, "x@example.com", ""]:
        assert send_sign_in_code(email) is None
    assert mail.outbox == []

    assert send_sign_in_code(EMAIL).user == owner.user
    assert [sent.to for sent in mail.outbox] == [[EMAIL]]


@pytest.mark.parametrize("make", [send_sign_in_code, make_phone_code])
def test_sign_4_an_owner_turned_off_a_moment_ago_gets_no_code(owner, monkeypatch, make):
    # Another Owner turns them off just after their email was found, before the lock.
    other = MembershipFactory(owner=True, business=owner.business)

    def found_then_turned_off(email):
        user = owner_by_email(email)
        turn_off(owner.business, owner.pk, by=other.user)
        return user

    monkeypatch.setattr("apps.users.services.owner_by_email", found_then_turned_off)

    assert make(EMAIL) is None
    assert mail.outbox == []
    turn_on(owner.business, owner.pk, by=other.user)
    assert not SignInCode.objects.exists()


def test_sign_3_capitals_and_spaces_never_matter_in_a_typed_email(owner):
    assert send_sign_in_code(" Anjali@EXAMPLE.com ").user == owner.user


def test_sign_5_the_code_has_6_digits_and_works_once(owner):
    record = send_sign_in_code(EMAIL)
    code = code_in_last_email()

    assert check_email_code(record.pk, code) == record
    assert check_email_code(record.pk, code) is None


@pytest.mark.parametrize(("minutes", "works"), [(9, True), (10, False)])
def test_sign_5_the_code_works_for_10_minutes(owner, minutes, works):
    record = send_sign_in_code(EMAIL)
    made_minutes_ago(record, minutes)

    assert (check_email_code(record.pk, code_in_last_email()) is not None) is works


def test_sign_5_a_code_works_only_in_the_browser_that_asked_for_it(owner):
    # A browser holds only the key of the code it asked for.
    record = send_sign_in_code(EMAIL)
    code = code_in_last_email()
    elsewhere = send_sign_in_code(MembershipFactory(owner=True).user.email)

    assert check_email_code(elsewhere.pk, code) is None
    assert check_email_code(record.pk, code) == record


def test_sign_7_the_email_names_the_business_and_says_never_to_share_the_code(owner):
    owner.business.name = "Sample & Sons"
    owner.business.save()

    send_sign_in_code(EMAIL)

    body = mail.outbox[-1].body
    assert f"sign in to Sample & Sons is {code_in_last_email()}." in body
    assert "Never share this code. Nobody will ever ask you for it" in body


def test_sign_24_the_same_form_sent_twice_emails_one_code(owner):
    key = uuid.uuid7()
    first = send_sign_in_code(EMAIL, key)

    # Neither limit of SIGN-9 counts: nothing new goes out.
    assert send_sign_in_code(EMAIL, key) == first
    assert len(mail.outbox) == 1
    assert check_email_code(first.pk, code_in_last_email()) == first


@pytest.mark.django_db(transaction=True)
def test_sign_24_the_same_form_sent_twice_at_one_moment_emails_one_code():
    MembershipFactory(owner=True, user__email=EMAIL)
    key = uuid.uuid7()

    first, second = at_once(*[lambda: send_sign_in_code(EMAIL, key)] * 2)

    assert first == second == SignInCode.objects.get()
    assert len(mail.outbox) == 1


def test_a_form_whose_code_ended_gets_a_new_one(owner):
    key = uuid.uuid7()
    first = send_sign_in_code(EMAIL, key)
    made_minutes_ago(first, 11)

    second = send_sign_in_code(EMAIL, key)

    assert second.pk != first.pk
    assert check_email_code(second.pk, code_in_last_email()) == second


def test_a_key_never_gives_the_code_of_another_owner(owner):
    key = uuid.uuid7()
    theirs = send_sign_in_code(MembershipFactory(owner=True).user.email, key)

    mine = send_sign_in_code(EMAIL, key)

    assert (mine.user, mine.pk != theirs.pk) == (owner.user, True)
    assert SignInCode.objects.count() == 2


def test_sign_8_a_new_code_ends_the_one_before(owner):
    first = send_sign_in_code(EMAIL)
    first_code = code_in_last_email()
    made_minutes_ago(first, 2)

    second = send_sign_in_code(EMAIL)

    assert check_email_code(first.pk, first_code) is None
    assert check_email_code(second.pk, code_in_last_email()) == second


def test_sign_9_an_owner_gets_one_code_a_minute(owner):
    record = send_sign_in_code(EMAIL)

    assert send_sign_in_code(EMAIL) is None
    assert len(mail.outbox) == 1

    made_minutes_ago(record, 1)
    assert send_sign_in_code(EMAIL) is not None


@pytest.mark.django_db(transaction=True)
def test_sign_9_two_asks_at_the_same_moment_send_one_code():
    # It hangs on timing, so a few pairs run: with no lock, some send two.
    for pair in range(1, 6):
        email = MembershipFactory(owner=True).user.email

        answers = at_once(
            lambda e=email: send_sign_in_code(e), lambda e=email: send_sign_in_code(e)
        )

        assert None in answers
        assert len(mail.outbox) == pair


def test_sign_9_an_owner_gets_3_codes_an_hour(owner):
    for _ in range(3):
        made_minutes_ago(send_sign_in_code(EMAIL), 20)

    assert send_sign_in_code(EMAIL) is None

    # The first one is then an hour old.
    made_minutes_ago(SignInCode.objects.order_by("created_at").first(), 41)
    assert send_sign_in_code(EMAIL) is not None


def test_sign_9_an_owner_gets_10_codes_a_day(owner):
    """With 3 an hour alone, a stranger who knows the email gets 72 codes a day to guess at."""
    for _ in range(10):
        send_sign_in_code(EMAIL)
        for code in SignInCode.objects.all():
            made_minutes_ago(code, 30)

    # The last ones are 30 and 60 minutes old, so the hour has room. The first is 5 hours old.
    assert send_sign_in_code(EMAIL) is None
    assert len(mail.outbox) == 10
    # A code by phone is still the way in (SIGN-14).
    assert make_phone_code(EMAIL) is not None

    made_minutes_ago(SignInCode.objects.order_by("created_at").first(), 19 * 60)
    assert send_sign_in_code(EMAIL) is not None


def test_sign_11_five_wrong_codes_end_the_code(owner):
    record = send_sign_in_code(EMAIL)
    code = code_in_last_email()

    for left in [4, 3, 2, 1, 0]:
        assert check_email_code(record.pk, another(code)) is None
        record.refresh_from_db()
        assert tries_left(record) == left

    assert check_email_code(record.pk, code) is None


@pytest.mark.django_db(transaction=True)
def test_sign_11_wrong_codes_typed_at_the_same_moment_each_count():
    # It hangs on timing, so a few rounds run: with no lock, some tries are lost.
    for _ in range(3):
        email = MembershipFactory(owner=True).user.email
        record = send_sign_in_code(email)
        wrong = another(code_in_last_email())

        at_once(*[lambda key=record.pk, code=wrong: check_email_code(key, code)] * 4)

        record.refresh_from_db()
        assert record.wrong_tries == 4


@pytest.mark.django_db(transaction=True)
def test_sign_5_the_right_code_sent_twice_at_the_same_moment_works_once():
    for _ in range(3):
        record = send_sign_in_code(MembershipFactory(owner=True).user.email)
        code = code_in_last_email()

        answers = at_once(*[lambda key=record.pk, code=code: check_email_code(key, code)] * 2)

        assert record in answers
        assert None in answers


def test_sign_11_an_email_with_no_owner_leaves_no_code_to_try():
    assert send_sign_in_code("nobody@example.com") is None
    assert tries_left(None) == 0


@pytest.mark.parametrize("mailer", ["BrokenMailer", "SilentMailer"])
def test_sign_12_an_email_that_cannot_be_sent_leaves_no_code_and_spends_no_limit(
    owner, settings, mailer
):
    working = settings.MAILERS
    earlier = send_sign_in_code(EMAIL)
    earlier_code = code_in_last_email()
    made_minutes_ago(earlier, 2)
    settings.MAILERS = {"default": {"BACKEND": f"{__name__}.{mailer}"}}

    with pytest.raises(CodeNotSent):
        send_sign_in_code(EMAIL)

    assert list(SignInCode.objects.all()) == [earlier]
    assert check_email_code(earlier.pk, earlier_code) == earlier
    # At once, with no minute to wait.
    settings.MAILERS = working
    assert send_sign_in_code(EMAIL) is not None


def test_sign_12_the_log_of_a_failed_email_never_holds_the_address(owner, settings, caplog):
    settings.MAILERS = {"default": {"BACKEND": f"{__name__}.BrokenMailer"}}

    with pytest.raises(CodeNotSent):
        send_sign_in_code(EMAIL)

    assert "did not go out: OSError" in caplog.text
    assert EMAIL not in caplog.text


def test_sign_23_a_code_is_kept_only_as_a_hash_made_with_the_secret_key(owner, settings):
    record = send_sign_in_code(EMAIL)
    code = code_in_last_email()

    assert code not in record.code_hash
    assert record.code_hash != hashlib.sha256(code.encode()).hexdigest()
    settings.SECRET_KEY = "another server's secret key"
    assert record.code_hash != code_hash(code)


def test_sign_2_an_owner_signs_in_with_the_code(owner):
    record = send_sign_in_code(EMAIL)

    signed_in = authenticate(
        None, sign_in_code_id=record.pk, email_code_secret=code_in_last_email()
    )

    assert signed_in == owner.user


def test_sign_33_a_code_never_lets_in_an_owner_who_was_turned_off_since(owner):
    # turn_off() ends the code too. Here only the membership says so.
    record = send_sign_in_code(EMAIL)
    owner.is_active = False
    owner.save()

    assert check_email_code(record.pk, code_in_last_email()) is None


def test_a_code_from_an_owner_is_never_a_code_by_email(owner):
    record = SignInCode.objects.create(
        user=MembershipFactory().user,
        made_by=owner.user,
        kind=CodeKind.FROM_OWNER,
        code_hash=code_hash("123456"),
        created_at=(sent := send_sign_in_code(EMAIL)).created_at,
        ends_at=sent.ends_at,
    )

    assert check_email_code(record.pk, "123456") is None
