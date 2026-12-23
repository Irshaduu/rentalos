"""The user and the membership (apps/users/models.py), and the people of a business
(services.py)."""

import threading
import time
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.http import Http404
from django.utils import timezone

from apps.businesses.models import Branch, Business, Godown
from apps.businesses.tests.factories import BranchFactory, BusinessFactory
from apps.core.tests.at_once import at_once
from apps.users.models import Membership, Role, User
from apps.users.selectors import membership_of, people_of
from apps.users.services import (
    add_user,
    edit_user,
    note_visit,
    set_up_business,
    turn_off,
    turn_on,
)
from apps.users.tests.factories import DeveloperFactory, MembershipFactory, UserFactory

SAMPLE = {
    "name": "Sample Rentals",
    "branch_name": "Main",
    "godown_name": "Main",
    "owner_name": "Anjali",
    "owner_email": "anjali@example.com",
}


@pytest.fixture
def owner(db):
    return MembershipFactory(owner=True)


def add(owner, key=None, **more):
    typed = {"by": owner.user, "name": "Biju", "role": Role.OFFICE_STAFF} | more
    return add_user(owner.business, owner.branch, key or uuid.uuid7(), **typed)


def wait_for_a_lock():
    """Waits until another connection to this database waits for a lock."""
    waiting = """
        SELECT count(*) FROM pg_stat_activity
        WHERE datname = current_database() AND wait_event_type = 'Lock'
    """
    with connection.cursor() as cursor:
        for _look in range(500):
            # Inside a transaction, PostgreSQL shows what it saw at the first look.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(waiting)
            if cursor.fetchone()[0]:
                return
            time.sleep(0.01)
    raise AssertionError("Nobody came to wait for the lock.")


def everything():
    """How many records there are, so a refused save shows that it left nothing."""
    models = (Business, Branch, Godown, User, Membership)
    return {model.__name__: model.objects.count() for model in models}


# ---------------------------------------------------------------------------
# The user


def test_the_project_uses_our_own_user():
    assert get_user_model() is User


@pytest.mark.django_db
def test_sign_3_no_two_users_share_an_email_whatever_its_capitals():
    UserFactory(email="anjali@example.com")
    again = UserFactory.build(email="Anjali@Example.COM")

    with pytest.raises(ValidationError, match="already has this email"):
        again.validate_constraints()
    with pytest.raises(IntegrityError), transaction.atomic():
        again.save()


@pytest.mark.django_db
def test_sign_2_many_people_may_have_no_email():
    UserFactory()
    UserFactory()

    assert User.objects.filter(email="").count() == 2


@pytest.mark.django_db
def test_a_username_in_other_capitals_is_the_same_username():
    DeveloperFactory(username="developer")
    again = DeveloperFactory.build(username="Developer")

    with pytest.raises(ValidationError, match="already has this username"):
        again.validate_constraints()
    with pytest.raises(IntegrityError), transaction.atomic():
        again.save()


def test_a_person_shows_their_name_and_the_developer_their_username():
    assert User(username="0f", first_name="Anjali").shown_name() == "Anjali"
    assert User(username="developer", is_staff=True).shown_name() == "developer"


# ---------------------------------------------------------------------------
# The membership


def test_role_1_four_roles_are_fixed_in_the_code():
    assert Role.values == ["owner", "accountant", "office_staff", "godown_manager"]


@pytest.mark.django_db
def test_role_1_postgresql_refuses_a_role_it_does_not_know():
    member = MembershipFactory()

    with pytest.raises(IntegrityError), transaction.atomic():
        Membership.objects.filter(pk=member.pk).update(role="site_manager")


@pytest.mark.django_db
def test_role_2_the_role_is_on_the_membership_one_per_user_for_now():
    member = MembershipFactory()
    second = MembershipFactory.build(
        business=(other := BusinessFactory()),
        branch=Branch.objects.for_business(other).get(),
        user=member.user,
    )

    assert not hasattr(member.user, "role")
    with pytest.raises(ValidationError, match="already belongs to a business"):
        second.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        second.save()


@pytest.mark.django_db
def test_bus_4_a_membership_stays_in_a_branch_of_its_own_business():
    member = MembershipFactory()
    member.branch = BranchFactory()

    with pytest.raises(ValidationError, match="another business"):
        member.full_clean()
    with pytest.raises(IntegrityError, match="same_business"), transaction.atomic():
        member.save()
        connection.check_constraints()


@pytest.mark.django_db
@pytest.mark.parametrize("flag", ["is_staff", "is_superuser"])
def test_sign_34_the_developer_is_never_a_member(flag):
    developer = UserFactory(**{flag: True})
    member = MembershipFactory()
    member.user = developer

    with pytest.raises(ValidationError, match="never a member"):
        member.full_clean()


@pytest.mark.django_db
def test_sign_34_a_developer_gets_no_membership_whatever_the_data_says():
    member = MembershipFactory(user__is_staff=True)

    assert membership_of(member.user) is None


@pytest.mark.django_db
def test_a_user_with_a_membership_is_never_deleted():
    with pytest.raises(ProtectedError):
        MembershipFactory().user.delete()


@pytest.mark.django_db
def test_a_membership_comes_with_its_business_and_its_branch_in_one_query(
    django_assert_num_queries,
):
    member = MembershipFactory()
    user = User.objects.get(pk=member.user.pk)

    with django_assert_num_queries(1):
        found = membership_of(user)
        assert (found.business, found.branch) == (member.business, member.branch)
        assert membership_of(user) is found


# ---------------------------------------------------------------------------
# A new business


@pytest.mark.django_db
def test_a_new_business_starts_with_a_branch_a_godown_and_its_owner():
    business = set_up_business(**SAMPLE)

    branch = Branch.objects.for_business(business).get()
    godown = Godown.objects.for_business(business).for_branch(branch).get()
    owner = people_of(business).get()
    assert [business.name, branch.name, godown.name] == ["Sample Rentals", "Main", "Main"]
    assert (owner.branch, owner.role, owner.is_active) == (branch, Role.OWNER, True)
    assert (owner.user.shown_name(), owner.user.email) == ("Anjali", "anjali@example.com")


@pytest.mark.django_db
def test_sign_2_the_first_owner_has_no_password():
    owner = people_of(set_up_business(**SAMPLE)).get()

    assert not owner.user.has_usable_password()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("wrong", "said"),
    [
        ({"owner_email": " "}, "needs an email"),
        ({"owner_email": "anjali"}, "valid email"),
        ({"owner_name": " "}, "Type the person's name"),
        ({"godown_name": ""}, "blank"),
        ({"name": ""}, "blank"),
    ],
)
def test_sign_3_a_business_with_a_part_refused_leaves_nothing_behind(wrong, said):
    with pytest.raises(ValidationError, match=said):
        set_up_business(**SAMPLE | wrong)

    assert set(everything().values()) == {0}


@pytest.mark.django_db
def test_sign_3_an_email_in_use_makes_no_second_business():
    set_up_business(**SAMPLE)
    before = everything()

    with pytest.raises(ValidationError, match="already has this email"):
        set_up_business(**SAMPLE | {"owner_email": "ANJALI@example.com"})

    assert everything() == before


# ---------------------------------------------------------------------------
# Adding and changing a person


def test_sign_37_a_person_is_added_with_a_name_and_a_role(owner):
    added, added_now = add(owner, name="  Biju  K ")

    assert added_now is True
    assert (added.business, added.branch) == (owner.business, owner.branch)
    assert (added.user.shown_name(), added.role) == ("Biju K", Role.OFFICE_STAFF)
    assert added.last_here_at is None
    assert not added.user.has_usable_password()


def test_sign_37_an_owner_needs_an_email_too(owner):
    before = everything()

    with pytest.raises(ValidationError, match="needs an email"):
        add(owner, role=Role.OWNER)

    assert everything() == before
    added, _now = add(owner, role=Role.OWNER, email=" biju@example.com ")
    assert added.user.email == "biju@example.com"


def test_sign_2_an_email_is_not_kept_for_a_person_who_signs_in_with_a_code(owner):
    added, _now = add(owner, email="biju@example.com")

    assert added.user.email == ""


@pytest.mark.parametrize("wrong", [{"name": " "}, {"role": "site_manager"}, {"role": ""}])
def test_sign_37_a_person_with_no_name_or_no_known_role_is_refused(owner, wrong):
    before = everything()

    with pytest.raises(ValidationError):
        add(owner, **wrong)

    assert everything() == before


def test_sign_24_the_same_form_sent_twice_adds_one_person(owner):
    key = uuid.uuid7()
    first, _now = add(owner, key)
    before = everything()

    again, added_now = add(owner, key, name="Typed again")

    assert added_now is False
    assert (again, again.user.shown_name()) == (first, "Biju")
    assert everything() == before


@pytest.mark.django_db(transaction=True)
def test_sign_24_the_same_form_sent_twice_at_one_moment_adds_one_person():
    owner = MembershipFactory(owner=True)
    key = uuid.uuid7()

    answers = at_once(lambda: add(owner, key), lambda: add(owner, key))

    assert sorted(added_now for _person, added_now in answers) == [False, True]
    assert everything()["User"] == everything()["Membership"] == 2


def test_a_key_of_another_businesss_person_adds_nobody(owner):
    theirs = MembershipFactory()
    before = everything()

    with pytest.raises(Http404):
        add(owner, theirs.pk)

    assert everything() == before


def test_sign_40_an_owner_changes_a_persons_name_and_role(owner):
    person = MembershipFactory(business=owner.business)

    edit_user(owner.business, person.pk, by=owner.user, name=" Biju ", role=Role.ACCOUNTANT)

    saved = people_of(owner.business).get(pk=person.pk)
    assert (saved.user.shown_name(), saved.role) == ("Biju", Role.ACCOUNTANT)


def test_sign_40_what_is_not_given_stays_as_it_is(owner):
    person = MembershipFactory(
        business=owner.business, role=Role.OFFICE_STAFF, user__first_name="Biju"
    )

    edit_user(owner.business, person.pk, by=owner.user, role=Role.ACCOUNTANT)
    edit_user(owner.business, person.pk, by=owner.user, name="Biju K")
    edit_user(owner.business, person.pk, by=owner.user)

    saved = people_of(owner.business).get(pk=person.pk)
    assert (saved.user.shown_name(), saved.role) == ("Biju K", Role.ACCOUNTANT)


def test_sign_40_an_owners_name_changes_but_nobody_becomes_or_stops_being_one(owner):
    person = MembershipFactory(business=owner.business)
    edit_user(owner.business, owner.pk, by=owner.user, name="Anjali", role=Role.OWNER)

    with pytest.raises(ValidationError, match="signs in another way"):
        edit_user(owner.business, person.pk, by=owner.user, role=Role.OWNER)
    with pytest.raises(ValidationError, match="signs in another way"):
        edit_user(owner.business, owner.pk, by=owner.user, role=Role.ACCOUNTANT)

    owner.refresh_from_db()
    owner.user.refresh_from_db()
    assert (owner.role, owner.user.shown_name()) == (Role.OWNER, "Anjali")


# ---------------------------------------------------------------------------
# Turning off and on


def test_sign_33_a_person_who_is_turned_off_has_no_place_in_the_business(owner):
    person = MembershipFactory(business=owner.business)

    turn_off(owner.business, person.pk, by=owner.user)

    assert membership_of(User.objects.get(pk=person.user.pk)) is None
    assert people_of(owner.business).get(pk=person.pk).is_active is False


def test_sign_38_a_person_can_be_turned_on_again(owner):
    person = MembershipFactory(business=owner.business)
    turn_off(owner.business, person.pk, by=owner.user)

    turn_on(owner.business, person.pk, by=owner.user)

    assert membership_of(User.objects.get(pk=person.user.pk)) == person


def test_turning_off_twice_changes_nothing_the_second_time(owner):
    person = MembershipFactory(business=owner.business)
    turn_off(owner.business, person.pk, by=owner.user)
    before = User.objects.get(pk=person.user.pk).password

    turn_off(owner.business, person.pk, by=owner.user)

    assert User.objects.get(pk=person.user.pk).password == before


def test_sign_38_an_owner_cannot_turn_themselves_off(owner):
    with pytest.raises(ValidationError, match="cannot turn yourself off"):
        turn_off(owner.business, owner.pk, by=owner.user)

    owner.refresh_from_db()
    assert owner.is_active


def test_sign_38_a_person_who_was_just_turned_off_turns_nobody_off(owner):
    other = MembershipFactory(owner=True, business=owner.business)
    turn_off(owner.business, other.pk, by=owner.user)

    with pytest.raises(PermissionDenied):
        turn_off(owner.business, owner.pk, by=other.user)

    owner.refresh_from_db()
    assert owner.is_active


@pytest.mark.django_db(transaction=True)
def test_sign_38_two_owners_who_turn_each_other_off_at_one_moment_leave_one():
    first = MembershipFactory(owner=True)
    second = MembershipFactory(owner=True, business=first.business)

    answers = at_once(
        lambda: turn_off(first.business, second.pk, by=first.user),
        lambda: turn_off(first.business, first.pk, by=second.user),
    )

    assert people_of(first.business).filter(is_active=True).count() == 1
    assert {type(answer) for answer in answers} == {Membership, PermissionDenied}


@pytest.mark.parametrize("change", ["turn_off", "turn_on", "edit_user"])
def test_a_person_of_another_business_is_not_found_and_stays_as_they_were(owner, change):
    theirs = MembershipFactory()
    calls = {
        "turn_off": lambda: turn_off(owner.business, theirs.pk, by=owner.user),
        "turn_on": lambda: turn_on(owner.business, theirs.pk, by=owner.user),
        "edit_user": lambda: edit_user(owner.business, theirs.pk, by=owner.user, name="X"),
    }

    with pytest.raises(Http404):
        calls[change]()

    before = (theirs.is_active, theirs.user.first_name)
    theirs.refresh_from_db()
    assert (theirs.is_active, User.objects.get(pk=theirs.user_id).first_name) == before


def changes_by(who, business, themselves):
    """What an Owner who is being turned off could do to come back in."""
    return {
        "turn_on": lambda: turn_on(business, themselves.pk, by=who),
        "add_user": lambda: add_user(
            business,
            themselves.branch,
            uuid.uuid7(),
            by=who,
            name="Door",
            role=Role.OWNER,
            email="door@example.com",
        ),
        "edit_user": lambda: edit_user(business, themselves.pk, by=who, name="Door"),
    }


@pytest.mark.parametrize("change", ["turn_on", "add_user", "edit_user"])
def test_sign_33_an_owner_who_was_just_turned_off_changes_nobody(owner, change):
    other = MembershipFactory(owner=True, business=owner.business)
    turn_off(owner.business, other.pk, by=owner.user)
    before = everything()

    with pytest.raises(PermissionDenied):
        changes_by(other.user, owner.business, other)[change]()

    other.refresh_from_db()
    assert (other.is_active, User.objects.get(pk=other.user_id).first_name) == (
        False,
        other.user.first_name,
    )
    assert everything() == before


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("change", ["turn_on", "add_user", "edit_user"])
def test_sign_33_a_change_that_waits_while_its_owner_is_turned_off_is_refused(change):
    owner = MembershipFactory(owner=True)
    other = MembershipFactory(owner=True, business=owner.business)
    turned_off = threading.Event()

    def turn_off_slowly():
        with transaction.atomic():
            turn_off(owner.business, other.pk, by=owner.user)
            turned_off.set()
            # Until the change of the other Owner stands at the lock.
            wait_for_a_lock()

    def change_meanwhile():
        turned_off.wait(timeout=10)
        return changes_by(other.user, owner.business, other)[change]()

    _off, answer = at_once(turn_off_slowly, change_meanwhile)

    assert isinstance(answer, PermissionDenied)
    assert people_of(owner.business).filter(is_active=True).get() == owner


# ---------------------------------------------------------------------------
# Who was last here


def test_sign_39_the_list_says_when_each_person_was_last_here(owner):
    here = MembershipFactory(business=owner.business, user__first_name="biju")
    MembershipFactory(business=owner.business, user__first_name="Anu", is_active=False)
    MembershipFactory(business=owner.business, user__first_name="Chitra")
    MembershipFactory(user__first_name="Someone else")
    User.objects.filter(pk=owner.user.pk).update(first_name="Zara")

    note_visit(here)

    seen = [
        (person.user.first_name, person.is_active, person.last_here_at is not None)
        for person in people_of(owner.business)
    ]
    assert seen == [
        ("biju", True, True),
        # Not signed in yet.
        ("Chitra", True, False),
        ("Zara", True, False),
        ("Anu", False, False),
    ]


@pytest.mark.django_db
def test_sign_39_a_visit_is_written_at_most_once_in_5_minutes(django_assert_num_queries):
    member = MembershipFactory()
    note_visit(member)

    with django_assert_num_queries(0):
        note_visit(member)

    earlier = member.last_here_at - timedelta(minutes=5)
    Membership.objects.filter(pk=member.pk).update(last_here_at=earlier)
    member.refresh_from_db()
    note_visit(member)
    member.refresh_from_db()
    assert timezone.now() - member.last_here_at < timedelta(minutes=1)
