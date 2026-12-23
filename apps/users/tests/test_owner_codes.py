"""A code from an Owner (apps/users/services.py, SIGN-15 to SIGN-22)."""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import authenticate, user_login_failed
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from django.views.debug import ExceptionReporter

from apps.core.tests.at_once import at_once
from apps.users.models import CodeKind, Role, SignInCode
from apps.users.selectors import CODE_LETTERS, plain_code, shown_code
from apps.users.services import (
    check_letter_code,
    code_hash,
    make_sign_in_code,
    turn_off,
    turn_on,
)
from apps.users.tests.factories import MembershipFactory, SignInCodeFactory


@pytest.fixture
def person(db):
    return MembershipFactory(role=Role.OFFICE_STAFF)


@pytest.fixture
def owner(person):
    return MembershipFactory(owner=True, business=person.business)


def made(person, owner, new_key=None):
    """A new code for this person, and its record."""
    return make_sign_in_code(owner.business, person.pk, new_key or uuid.uuid7(), by=owner.user)


def made_minutes_ago(record, minutes):
    record.created_at -= timedelta(minutes=minutes)
    record.ends_at -= timedelta(minutes=minutes)
    record.save()


def test_sign_15_an_owner_makes_a_code_that_signs_one_person_in(person, owner):
    code, record = made(person, owner)

    assert (record.user, record.kind) == (person.user, CodeKind.FROM_OWNER)
    assert authenticate(None, letter_code_secret=code) == person.user


def test_sign_15_a_code_is_never_made_for_an_owner(owner):
    other = MembershipFactory(owner=True, business=owner.business)

    with pytest.raises(ValidationError, match="signs in with their own email"):
        made(other, owner)
    assert not SignInCode.objects.exists()


def test_sign_33_a_code_is_never_made_for_a_person_who_is_turned_off(person, owner):
    turn_off(owner.business, person.pk, by=owner.user)

    with pytest.raises(ValidationError, match="turned off"):
        made(person, owner)
    assert not SignInCode.objects.exists()


def test_a_person_of_another_business_is_not_found(person):
    with pytest.raises(Http404):
        made(person, MembershipFactory(owner=True))
    assert not SignInCode.objects.exists()


def test_sign_16_a_code_is_8_letters_with_no_vowel_and_nothing_like_a_digit(person, owner):
    assert len(set(CODE_LETTERS)) == 20
    assert not set(CODE_LETTERS) & set("AEIOUY0123456789")

    for _ in range(30):
        code, _record = made(person, owner)
        assert len(code) == 8
        assert set(code) <= set(CODE_LETTERS)


def test_sign_16_a_code_shows_in_two_groups_of_4():
    assert shown_code("BCDFGHJK") == "BCDF-GHJK"


@pytest.mark.parametrize(
    "typed",
    ["BCDF-GHJK", "bcdf-ghjk", " BCDFGHJK ", "bcdf ghjk", "B C D F G H J K", "Bcdf\u2013Ghjk"],
)
def test_sign_16_capitals_spaces_and_the_dash_never_matter(person, owner, typed):
    record = SignInCodeFactory(user=person.user, made_by=owner.user, code="BCDFGHJK")

    assert check_letter_code(typed) == record


@pytest.mark.django_db
@pytest.mark.parametrize("typed", ["", "BCDF", "BCDFGHJKL", "ABCDFGHJ", "BCDFGHJ1", "anjali"])
def test_sign_16_what_cannot_be_a_code_is_none(typed):
    assert plain_code(typed) is None
    assert check_letter_code(typed) is None


def test_sign_17_a_code_works_once(person, owner):
    code, record = made(person, owner)

    assert check_letter_code(code) == record
    assert check_letter_code(code) is None


@pytest.mark.parametrize(("minutes", "works"), [(9, True), (10, False)])
def test_sign_17_a_code_works_for_10_minutes(person, owner, minutes, works):
    code, record = made(person, owner)
    made_minutes_ago(record, minutes)

    assert (check_letter_code(code) is not None) is works


def test_sign_17_a_new_code_ends_the_one_before_for_the_same_person_only(person, owner):
    other = MembershipFactory(business=owner.business)
    first, _ = made(person, owner)
    others, _ = made(other, owner)

    second, _ = made(person, owner)

    assert check_letter_code(first) is None
    assert check_letter_code(second) is not None
    assert check_letter_code(others) is not None


def test_sign_17_an_ended_code_is_in_the_past_for_every_clock(person, owner, monkeypatch):
    first, record = made(person, owner)
    made(person, owner)

    # A device that read its clock just before the new code was made, and asked
    # PostgreSQL just after.
    just_before = record.created_at + timedelta(microseconds=1)
    monkeypatch.setattr("apps.users.services.timezone.now", lambda: just_before)

    assert check_letter_code(first) is None


def test_sign_18_the_same_tap_sent_twice_shows_no_second_code_and_keeps_the_first(person, owner):
    new_key = uuid.uuid7()
    code, record = made(person, owner, new_key)

    assert made(person, owner, new_key) is None

    assert SignInCode.objects.count() == 1
    assert check_letter_code(code) == record


def test_a_key_sent_again_for_another_person_is_not_found(person, owner):
    other = MembershipFactory(business=owner.business)
    new_key = uuid.uuid7()
    code, record = made(person, owner, new_key)

    with pytest.raises(Http404):
        made(other, owner, new_key)
    assert check_letter_code(code) == record


def test_sign_19_a_code_keeps_who_made_it_for_whom_and_when(person, owner):
    before = timezone.now()
    code, record = made(person, owner)
    check_letter_code(code)

    record.refresh_from_db()
    assert (record.made_by, record.user) == (owner.user, person.user)
    assert before <= record.created_at <= record.used_at <= timezone.now()


def test_sign_19_a_used_code_stays_as_it_was_when_a_new_one_is_made(person, owner):
    code, record = made(person, owner)
    check_letter_code(code)
    record.refresh_from_db()
    ends_at = record.ends_at

    made(person, owner)

    record.refresh_from_db()
    assert record.ends_at == ends_at


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "has_maker"),
    [
        (CodeKind.EMAIL, True),
        (CodeKind.BY_PHONE, True),
        (CodeKind.FROM_OWNER, False),
        ("sms", True),
    ],
)
def test_sign_19_postgresql_refuses_a_code_with_the_wrong_maker_or_kind(kind, has_maker):
    record = SignInCodeFactory.build(user=MembershipFactory().user, made_by=None, kind=kind)
    if has_maker:
        record.made_by = MembershipFactory(owner=True).user

    with pytest.raises(IntegrityError, match="kind_and_maker"), transaction.atomic():
        record.save()


@pytest.mark.django_db
def test_postgresql_never_keeps_one_code_for_two_people():
    SignInCodeFactory(code="BCDFGHJK")

    with pytest.raises(IntegrityError, match="letters_once"), transaction.atomic():
        SignInCodeFactory(code="BCDFGHJK")
    with pytest.raises(IntegrityError, match="letters_once"), transaction.atomic():
        SignInCodeFactory(code="BCDFGHJK", kind=CodeKind.BY_PHONE, made_by=None)


def test_sign_20_every_code_that_does_not_work_gets_the_same_answer(person, owner):
    used, _ = made(person, owner)
    check_letter_code(used)
    ended, record = made(person, owner)
    made_minutes_ago(record, 11)
    off = MembershipFactory(business=owner.business, is_active=False).user
    SignInCodeFactory(user=off, made_by=owner.user, code="ZZZZZZZZ")
    SignInCodeFactory(user=owner.user, made_by=owner.user, code="XXXXXXXX")

    # Used, ended, for a person who is turned off, for an Owner, and never made.
    for code in [used, ended, "ZZZZZZZZ", "XXXXXXXX", "BBBBBBBB"]:
        assert authenticate(None, letter_code_secret=code) is None


def test_a_code_by_email_is_never_a_code_from_an_owner(owner):
    now = timezone.now()
    SignInCode.objects.create(
        user=owner.user,
        kind=CodeKind.EMAIL,
        code_hash=code_hash("BCDFGHJK"),
        created_at=now,
        ends_at=now + timedelta(minutes=10),
    )

    assert check_letter_code("BCDFGHJK") is None


@pytest.mark.django_db(transaction=True)
def test_sign_22_two_devices_with_one_code_at_the_same_moment_meet_at_a_lock():
    person = MembershipFactory()
    owner = MembershipFactory(owner=True, business=person.business)
    code, record = made(person, owner)

    answers = at_once(lambda: check_letter_code(code), lambda: check_letter_code(code))

    assert record in answers
    assert None in answers


@pytest.mark.django_db(transaction=True)
def test_sign_17_two_new_codes_at_the_same_moment_leave_one_that_works():
    person = MembershipFactory()
    owner = MembershipFactory(owner=True, business=person.business)

    # It hangs on timing, so a few pairs run: with no lock, some leave two.
    for _ in range(5):
        answers = at_once(lambda: made(person, owner), lambda: made(person, owner))

        working = [code for code, _record in answers if check_letter_code(code) is not None]
        assert len(working) == 1


def test_sign_33_turning_a_person_off_ends_their_code_for_good(person, owner):
    code, _ = made(person, owner)

    turn_off(owner.business, person.pk, by=owner.user)
    assert check_letter_code(code) is None

    turn_on(owner.business, person.pk, by=owner.user)
    assert check_letter_code(code) is None


def test_sign_33_turning_an_owner_off_ends_the_codes_they_made_for_others(person, owner):
    # One of those would let them in as that person.
    other = MembershipFactory(owner=True, business=owner.business)
    code, _ = made(person, owner)
    others, _ = made(MembershipFactory(business=owner.business), other)

    turn_off(owner.business, owner.pk, by=other.user)

    assert check_letter_code(code) is None
    assert check_letter_code(others) is not None


def test_sign_33_an_owner_who_was_just_turned_off_makes_no_code(person, owner):
    # Their page opened before the Turn off, so its guard let them through.
    other = MembershipFactory(owner=True, business=owner.business)
    turn_off(owner.business, owner.pk, by=other.user)

    with pytest.raises(PermissionDenied):
        made(person, owner)
    assert not SignInCode.objects.exists()


def broken(*args, **kwargs):
    raise RuntimeError("It broke.")


def frames_that_show(code, failed):
    """The functions whose frame shows this code in an error report, and all its functions.
    This file's own frames hold the code too, so they are left out."""
    report = ExceptionReporter(None, failed.type, failed.value, failed.tb)
    frames = [
        frame for frame in report.get_traceback_data()["frames"] if frame["filename"] != __file__
    ]
    showing = [frame["function"] for frame in frames if code in str(frame["vars"])]
    return showing, [frame["function"] for frame in frames]


def test_sign_23_an_error_while_a_code_is_checked_shows_no_code_in_its_report(
    person, owner, monkeypatch
):
    monkeypatch.setattr("apps.users.services._lets_in", broken)
    code, _ = made(person, owner)

    with pytest.raises(RuntimeError) as failed:
        authenticate(None, letter_code_secret=code)

    # Django's authenticate, our backend, the service, and transaction.atomic around it.
    showing, functions = frames_that_show(code, failed)
    assert "check_letter_code" in functions
    assert showing == []


def test_sign_23_an_error_while_a_code_is_made_shows_no_code_in_its_report(
    person, owner, monkeypatch
):
    monkeypatch.setattr("apps.users.services._end_open_codes", broken)
    monkeypatch.setattr("apps.users.services.secrets.choice", lambda letters: "B")

    with pytest.raises(RuntimeError) as failed:
        made(person, owner)

    showing, functions = frames_that_show("BBBBBBBB", failed)
    assert "make_sign_in_code" in functions
    assert showing == []


@pytest.mark.django_db
def test_sign_23_a_failed_code_reaches_djangos_signal_masked():
    told = []

    def receiver(sender, credentials, **kwargs):
        told.append(credentials)

    user_login_failed.connect(receiver)
    try:
        authenticate(None, letter_code_secret="BCDF-GHJK")
        authenticate(None, sign_in_code_id=uuid.uuid7(), email_code_secret="123456")
    finally:
        user_login_failed.disconnect(receiver)

    assert "GHJK" not in str(told)
    assert "123456" not in str(told)
    assert len(told) == 2
