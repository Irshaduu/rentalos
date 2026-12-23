"""A double tap never saves a record twice (apps/businesses/services.py, docs/ARCHITECTURE.md).

The tests save branches, because a branch is a real record with a unique name.
"""

import threading
import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.http import Http404

from apps.businesses.models import Branch, Business
from apps.businesses.services import save_once
from apps.businesses.tests.factories import BranchFactory, BusinessFactory


@pytest.fixture
def business(db):
    return BusinessFactory(first_branch=None)


def new_branch(business, key=None, name="Main"):
    return Branch(id=key or uuid.uuid7(), business=business, name=name)


def test_a_new_record_is_saved_and_says_so(business):
    branch = new_branch(business)

    saved, saved_now = save_once(branch)

    assert saved_now is True
    assert saved is branch
    assert Branch.objects.for_business(business).get().pk == branch.pk


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("Typed again", id="PostgreSQL refuses the key"),
        pytest.param("Main", id="full_clean refuses the name"),
    ],
)
def test_a_second_send_gets_the_saved_record_with_its_first_values(business, name):
    key = uuid.uuid7()
    save_once(new_branch(business, key, name="Main"))

    saved, saved_now = save_once(new_branch(business, key, name=name))

    assert saved_now is False
    assert saved.pk == key
    assert saved.name == "Main"
    # The refused save left the test's own transaction working.
    assert Branch.objects.for_business(business).get().name == "Main"


def test_a_second_send_that_fails_the_checks_still_gets_the_saved_record(business):
    # The first try was saved, its answer was lost, and the person then cleared a box.
    key = uuid.uuid7()
    save_once(new_branch(business, key, name="Main"))

    saved, saved_now = save_once(new_branch(business, key, name=""))

    assert saved_now is False
    assert saved.name == "Main"


def test_a_normal_save_costs_no_extra_look(business, django_assert_num_queries):
    # The two checks (the business exists, the name is free), then the save, inside its
    # savepoint and the release. No look for the key: that comes only after a refusal.
    with django_assert_num_queries(5):
        save_once(new_branch(business))


def two_sends_at_once(business, key):
    """What each of two sends at the same moment answers: did this one save it?"""
    start = threading.Barrier(2)
    answers = []

    def send():
        start.wait()
        try:
            answers.append(save_once(new_branch(business, key, name=f"Same {key}"))[1])
        finally:
            connection.close()

    sends = [threading.Thread(target=send) for _ in range(2)]
    for each in sends:
        each.start()
    for each in sends:
        each.join()
    return answers


@pytest.mark.django_db(transaction=True)
def test_two_sends_at_the_same_moment_save_one_record():
    # Two connections each need a real commit. Which send wins is left to chance, so
    # a few pairs run: every order must end the same way.
    business = BusinessFactory(first_branch=None)

    for _ in range(5):
        key = uuid.uuid7()

        assert sorted(two_sends_at_once(business, key)) == [False, True]
        assert Branch.objects.for_business(business).filter(pk=key).count() == 1


def test_a_key_taken_in_another_business_is_not_found_and_changes_nothing(business):
    theirs = BranchFactory(name="Theirs")

    with pytest.raises(Http404):
        save_once(new_branch(business, theirs.pk, name="Ours"))

    assert not Branch.objects.for_business(business).exists()
    theirs.refresh_from_db()
    assert theirs.name == "Theirs"


def test_a_key_that_is_not_a_uuid7_is_not_found_and_saves_nothing(business):
    # An address typed by hand can hold any UUID.
    with pytest.raises(Http404):
        save_once(new_branch(business, uuid.uuid4()))

    assert not Branch.objects.for_business(business).exists()


def test_a_key_taken_in_another_branch_is_not_found(planted, business):
    here, there = BranchFactory(business=business), BranchFactory(business=business)
    key = uuid.uuid7()
    save_once(planted(id=key, business=business, branch=here))

    with pytest.raises(Http404):
        save_once(planted(id=key, business=business, branch=there))


def test_a_repeat_in_the_same_branch_gets_the_saved_record(planted, business):
    here = BranchFactory(business=business)
    key = uuid.uuid7()
    save_once(planted(id=key, business=business, branch=here))

    saved, saved_now = save_once(planted(id=key, business=business, branch=here))

    assert saved_now is False
    assert saved.pk == key


def under(planted_under, business):
    """Two parents in one branch, and a new record's maker for each."""
    parent_model, child_model = planted_under
    branch = BranchFactory(business=business)
    first, second = (parent_model.objects.create(business=business, branch=branch) for _ in "ab")

    def child(key, parent):
        return child_model(id=key, business=business, branch=branch, parent=parent)

    return first, second, child


def test_a_key_taken_under_another_parent_is_not_found(planted_under, business):
    first, second, child = under(planted_under, business)
    key = uuid.uuid7()
    save_once(child(key, first), parent="parent")

    with pytest.raises(Http404):
        save_once(child(key, second), parent="parent")


def test_a_repeat_under_the_same_parent_gets_the_saved_record(planted_under, business):
    first, _second, child = under(planted_under, business)
    key = uuid.uuid7()
    save_once(child(key, first), parent="parent")

    saved, saved_now = save_once(child(key, first), parent="parent")

    assert saved_now is False
    assert saved.parent_id == first.pk


def test_a_record_with_no_business_must_name_its_parent(db):
    # With no business to compare, a key of someone else's record would pass for a repeat.
    # A sign-in code names its user. The business itself has no business link either.
    other = BusinessFactory()

    with pytest.raises(ValueError, match="no business, so name its parent"):
        save_once(Business(id=other.pk, name="Another name"))
    assert not Business.objects.filter(name="Another name").exists()


def test_a_real_rule_still_refuses_with_a_new_key(business):
    save_once(new_branch(business, name="Main"))

    with pytest.raises(ValidationError, match="already has a branch with this name"):
        save_once(new_branch(business, name="Main"))

    assert Branch.objects.for_business(business).count() == 1


def test_a_record_is_checked_before_it_is_saved(business):
    with pytest.raises(ValidationError) as refused:
        save_once(new_branch(business, name=""))

    assert list(refused.value.message_dict) == ["name"]
    assert not Branch.objects.for_business(business).exists()


def test_a_rule_only_postgresql_knows_still_refuses(business, monkeypatch):
    # The name was free when it was checked, then another person took it.
    save_once(new_branch(business, name="Main"))
    monkeypatch.setattr(Branch, "full_clean", lambda *args, **kwargs: None)

    with pytest.raises(IntegrityError):
        save_once(new_branch(business, name="Main"))

    # The refused save left the test's own transaction working.
    assert Branch.objects.for_business(business).count() == 1
