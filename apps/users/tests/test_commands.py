"""The developer's commands (apps/users/management/commands/)."""

import io
import re

import pytest
from django.contrib.auth import authenticate
from django.core import mail
from django.core.management import CommandError, call_command

from apps.businesses.models import Business
from apps.users.models import CodeKind, Role, SignInCode
from apps.users.selectors import people_of
from apps.users.services import CodeNotSent, check_email_code, send_sign_in_code
from apps.users.tests.factories import MembershipFactory
from apps.users.tests.test_email_codes import BrokenMailer, made_minutes_ago

EMAIL = "anjali@example.com"

pytestmark = pytest.mark.django_db


def said_by(command, *arguments):
    out = io.StringIO()
    call_command(command, *arguments, stdout=out)
    return out.getvalue()


def phoned_code():
    said = said_by("sign_in_code", EMAIL)
    return re.match(r"Code ([A-Z]{4}-[A-Z]{4})\. It works once, on any device", said)[1]


@pytest.fixture
def owner():
    return MembershipFactory(owner=True, user__email=EMAIL).user


def test_a_business_is_set_up_and_its_owner_can_ask_for_a_code_at_once():
    said = said_by("set_up_business", "Sample Rentals", "Anjali", EMAIL)

    assert "Sample Rentals is ready" in said
    owner = people_of(Business.objects.get()).get()
    assert owner.user.shown_name() == "Anjali"
    assert send_sign_in_code(EMAIL).user == owner.user


def test_a_refused_business_says_why_in_plain_words(owner):
    with pytest.raises(CommandError, match="already has this email"):
        said_by("set_up_business", "Sample Rentals", "Anjali", EMAIL)


def test_sign_14_an_owner_gets_in_by_phone_on_a_day_when_no_email_goes_out(owner, settings):
    mailer = f"{BrokenMailer.__module__}.{BrokenMailer.__name__}"
    settings.MAILERS = {"default": {"BACKEND": mailer}}
    with pytest.raises(CodeNotSent):
        send_sign_in_code(EMAIL)

    code = phoned_code()

    assert authenticate(None, letter_code_secret=code) == owner
    # It works once.
    assert authenticate(None, letter_code_secret=code) is None


def test_sign_14_a_stranger_who_asks_for_codes_by_email_never_stops_the_one_by_phone(owner):
    # The stranger's asks spend the 3 emails of the hour, so the Owner gets none.
    for _ in range(3):
        made_minutes_ago(send_sign_in_code(EMAIL), 5)
    assert send_sign_in_code(EMAIL) is None

    code = phoned_code()

    # The hour of the first asks ends, and the stranger asks again at once.
    SignInCode.objects.filter(kind=CodeKind.EMAIL).delete()
    assert send_sign_in_code(EMAIL) is not None
    assert authenticate(None, letter_code_secret=code) == owner


def test_sign_14_a_code_by_phone_leaves_the_one_by_email_and_its_limits_alone(owner):
    record = send_sign_in_code(EMAIL)
    emailed = mail.outbox[-1].subject[:6]

    phoned_code()

    assert check_email_code(record.pk, emailed) == record
    made_minutes_ago(record, 2)
    assert send_sign_in_code(EMAIL) is not None


def test_sign_14_a_new_code_by_phone_ends_the_one_before(owner):
    first, second = phoned_code(), phoned_code()

    assert authenticate(None, letter_code_secret=first) is None
    assert authenticate(None, letter_code_secret=second) == owner


def test_sign_14_a_code_by_phone_works_for_10_minutes(owner):
    code = phoned_code()
    made_minutes_ago(SignInCode.objects.get(), 10)

    assert authenticate(None, letter_code_secret=code) is None


@pytest.mark.parametrize(
    "who", [None, {"role": Role.ACCOUNTANT}, {"owner": True, "is_active": False}]
)
def test_sign_14_only_an_owner_who_is_turned_on_gets_a_code_by_phone(who):
    if who is not None:
        MembershipFactory(user__email=EMAIL, **who)

    with pytest.raises(CommandError, match="No Owner who is turned on has this email"):
        phoned_code()
    assert not SignInCode.objects.exists()
