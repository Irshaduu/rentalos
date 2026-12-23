"""The one backend every way in goes through (apps/users/backends.py), and the lockout of
the developer's password. The codes themselves: test_email_codes.py and test_owner_codes.py."""

from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import aauthenticate, authenticate
from django.utils import timezone

from apps.core.tests.at_once import at_once
from apps.users.models import Role, User
from apps.users.selectors import is_locked
from apps.users.services import clear_wrong_passwords, count_wrong_password
from apps.users.tests.factories import PASSWORD, DeveloperFactory, MembershipFactory

ADMIN_SIGN_IN = "/admin/login/"


@pytest.fixture
def developer(db):
    return DeveloperFactory(username="developer")


def wrong(user, times):
    for _ in range(times):
        count_wrong_password(user)
    user.refresh_from_db()


def last_wrong_password_was(user, minutes_ago):
    user.last_wrong_password_at = timezone.now() - timedelta(minutes=minutes_ago)
    user.save(update_fields=["last_wrong_password_at"])


def member_with_a_password(**more):
    """A member who somehow has a password, like one set by hand in the admin."""
    member = MembershipFactory(**more).user
    member.set_password(PASSWORD)
    member.save()
    return member


def signed_in(client):
    return "_auth_user_id" in client.session


@pytest.mark.django_db
@pytest.mark.parametrize("role", Role.values)
def test_sign_2_a_members_password_never_signs_them_in_and_is_not_counted(role):
    member = member_with_a_password(role=role)

    assert authenticate(None, username=member.username, password=PASSWORD) is None
    assert authenticate(None, username=member.username, password="wrong") is None
    member.refresh_from_db()
    assert member.wrong_passwords == 0


@pytest.mark.parametrize("typed", ["developer", "DEVELOPER", " developer "])
def test_sign_34_the_developer_signs_in_with_a_username_and_a_password(developer, typed):
    assert authenticate(None, username=typed, password=PASSWORD) == developer


def test_sign_34_the_developer_gets_in_at_the_admins_page_and_a_member_never_does(
    client, developer
):
    owner = member_with_a_password(owner=True)

    client.post(ADMIN_SIGN_IN, {"username": owner.username, "password": PASSWORD})
    assert not signed_in(client)

    client.post(ADMIN_SIGN_IN, {"username": "developer", "password": PASSWORD})
    assert signed_in(client)


def test_a_wrong_name_a_turned_off_developer_and_a_wrong_password_are_refused(developer):
    turned_off = DeveloperFactory(is_active=False)

    assert authenticate(None, username="nobody", password=PASSWORD) is None
    assert authenticate(None, username=turned_off.username, password=PASSWORD) is None
    assert authenticate(None, username="developer", password="wrong") is None
    assert authenticate(None, username="developer") is None


def test_djangos_async_sign_in_goes_through_the_same_check(developer):
    member = member_with_a_password()

    def signs_in(username):
        return async_to_sync(aauthenticate)(None, username=username, password=PASSWORD)

    assert signs_in(member.username) is None
    assert signs_in("developer") == developer


# ---------------------------------------------------------------------------
# The lockout (SIGN-35)


def test_sign_35_five_wrong_passwords_in_a_row_lock_and_four_do_not(developer):
    wrong(developer, 4)
    assert not is_locked(developer)

    wrong(developer, 1)
    assert is_locked(developer)


def test_sign_35_the_lock_ends_15_minutes_after_the_last_wrong_password(developer):
    wrong(developer, 5)

    last_wrong_password_was(developer, minutes_ago=14.5)
    assert is_locked(developer)

    last_wrong_password_was(developer, minutes_ago=15)
    assert not is_locked(developer)


def test_sign_35_a_wrong_password_after_15_minutes_starts_the_count_again(developer):
    wrong(developer, 4)
    last_wrong_password_was(developer, minutes_ago=16)

    wrong(developer, 1)

    assert developer.wrong_passwords == 1


def test_sign_35_a_try_while_locked_is_refused_and_not_counted(developer):
    wrong(developer, 5)
    before = developer.last_wrong_password_at

    assert authenticate(None, username="developer", password=PASSWORD) is None
    wrong(developer, 1)

    assert (developer.wrong_passwords, developer.last_wrong_password_at) == (5, before)


def test_sign_35_the_right_password_clears_the_count(developer, django_assert_num_queries):
    wrong(developer, 3)

    assert authenticate(None, username="developer", password=PASSWORD) == developer

    developer.refresh_from_db()
    assert (developer.wrong_passwords, developer.last_wrong_password_at) == (0, None)
    # With no count, nothing is written: only the locked read, inside its savepoint.
    with django_assert_num_queries(3):
        assert clear_wrong_passwords(developer) is True


def test_sign_35_the_right_password_after_five_wrong_ones_sent_with_it_is_refused(
    developer, monkeypatch
):
    # The check of a password is slow. Five wrong ones are counted while it runs.
    check_password = User.check_password

    def slow_check(user, raw):
        wrong(User.objects.get(pk=user.pk), 5)
        return check_password(user, raw)

    monkeypatch.setattr(User, "check_password", slow_check)

    assert authenticate(None, username="developer", password=PASSWORD) is None
    developer.refresh_from_db()
    assert is_locked(developer)


def test_sign_35_one_locked_account_never_locks_another(developer):
    other = DeveloperFactory()

    wrong(developer, 5)

    other.refresh_from_db()
    assert not is_locked(other)


def test_sign_35_the_admins_page_meets_the_lock_and_says_nothing_about_it(client, developer):
    for _ in range(5):
        client.post(ADMIN_SIGN_IN, {"username": "developer", "password": "wrong"})

    locked = client.post(ADMIN_SIGN_IN, {"username": "developer", "password": PASSWORD})
    nobody = client.post(ADMIN_SIGN_IN, {"username": "nobody", "password": PASSWORD})

    assert not signed_in(client)
    answer = "Please enter the correct username and password for a staff account."
    assert answer in locked.text
    assert answer in nobody.text


def test_sign_35_a_locked_account_takes_as_long_as_any_other(developer, monkeypatch):
    # The hasher runs for it too, so the time of the answer tells nothing.
    wrong(developer, 5)
    hashed = []
    set_password = User.set_password
    monkeypatch.setattr(
        User, "set_password", lambda user, raw: hashed.append(1) or set_password(user, raw)
    )

    authenticate(None, username="developer", password=PASSWORD)
    authenticate(None, username="nobody", password=PASSWORD)

    assert hashed == [1, 1]


@pytest.mark.django_db(transaction=True)
def test_sign_35_two_wrong_passwords_at_the_same_moment_count_as_two():
    # It hangs on timing, so a few pairs run: with no lock on the row, some count as one.
    developer = DeveloperFactory()

    for pair in (1, 2):
        at_once(*[lambda: count_wrong_password(developer)] * 2)

        developer.refresh_from_db()
        assert developer.wrong_passwords == 2 * pair
