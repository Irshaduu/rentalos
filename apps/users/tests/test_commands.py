"""The developer's commands (apps/users/management/commands/)."""

import io
import re

import pytest
from django.core import mail
from django.core.management import CommandError, call_command

from apps.businesses.models import Business
from apps.users.models import SignInCode
from apps.users.selectors import people_of, tries_left
from apps.users.services import check_email_code, send_sign_in_code
from apps.users.tests.factories import MembershipFactory

EMAIL = "anjali@example.com"

pytestmark = pytest.mark.django_db


def said_by(command, *arguments):
    out = io.StringIO()
    call_command(command, *arguments, stdout=out)
    return out.getvalue()


def phoned_code():
    return re.match(r"Code (\d{6}), for the browser that asked at", said_by("sign_in_code", EMAIL))[
        1
    ]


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


def test_sign_14_the_code_by_phone_takes_the_place_of_the_one_by_email(owner):
    record = send_sign_in_code(EMAIL)
    emailed = mail.outbox[-1].subject[:6]

    phoned = phoned_code()

    if phoned != emailed:  # One time in a million they are the same.
        assert check_email_code(record.pk, emailed) is None
    # It works for the browser that asked, which still holds the same key.
    assert check_email_code(record.pk, phoned) == record


def test_sign_14_the_code_by_phone_spends_no_limit_and_starts_its_tries_again(owner):
    record = send_sign_in_code(EMAIL)
    for _ in range(3):
        check_email_code(record.pk, "abcdef")

    phoned_code()

    record.refresh_from_db()
    assert tries_left(record) == 5
    assert SignInCode.objects.count() == 1


def test_sign_14_with_no_open_code_the_command_says_what_to_do(owner):
    with pytest.raises(CommandError, match="type their email on the sign-in page first"):
        phoned_code()


def test_sign_14_an_email_with_no_owner_gets_no_code():
    with pytest.raises(CommandError):
        phoned_code()
