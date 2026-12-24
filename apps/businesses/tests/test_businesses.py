"""The business, its branches and godowns (apps/businesses/models.py, docs/rules/businesses.md)."""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError

from apps.businesses.models import Branch, Godown
from apps.businesses.tests.factories import BranchFactory, BusinessFactory, GodownFactory

pytestmark = pytest.mark.django_db


def test_bus_3_a_godown_needs_a_branch():
    with pytest.raises(ValidationError) as refused:
        Godown(business=BusinessFactory(), name="Main").full_clean()

    assert list(refused.value.message_dict) == ["branch"]


def test_bus_3_a_godown_stays_in_a_branch_of_its_own_business():
    wrong = Godown(business=BusinessFactory(), branch=BranchFactory(), name="Main")

    with pytest.raises(ValidationError, match="another business"):
        wrong.full_clean()
    with pytest.raises(IntegrityError, match="same_business"), transaction.atomic():
        wrong.save()
        connection.check_constraints()


def test_bus_5_for_business_takes_only_a_business():
    business = BusinessFactory()

    for wrong in [None, business.pk, "Business 1", BranchFactory(business=business)]:
        with pytest.raises(TypeError, match="needs a Business"):
            Branch.objects.for_business(wrong)


def test_bus_5_for_branch_takes_only_a_branch():
    godown = GodownFactory()

    for wrong in [None, godown.branch.pk, "Main", godown.business]:
        with pytest.raises(TypeError, match="needs a Branch"):
            Godown.objects.for_business(godown.business).for_branch(wrong)


def test_bus_6_another_businesss_branch_finds_nothing():
    godown = GodownFactory()
    elsewhere = BranchFactory()

    assert not Godown.objects.for_business(godown.business).for_branch(elsewhere).exists()


def test_bus_7_a_branch_name_is_used_once_in_a_business_whatever_its_case():
    branch = BranchFactory(name="Main")
    again = Branch(business=branch.business, name="MAIN")

    with pytest.raises(ValidationError, match="already has a branch with this name"):
        again.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        again.save()


def test_bus_7_spaces_at_the_ends_of_a_branch_name_make_no_new_name():
    branch = BranchFactory(name="Main")
    again = Branch(business=branch.business, name=" Main ")

    with pytest.raises(ValidationError, match="already has a branch with this name"):
        again.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        again.save()


def test_bus_7_two_businesses_may_each_have_a_branch_of_the_same_name():
    BranchFactory(name="Main")
    other = Branch(business=BusinessFactory(first_branch=None), name="Main")

    other.full_clean()
    other.save()


def test_bus_7_a_godown_name_is_used_once_in_a_branch_whatever_its_case():
    godown = GodownFactory(name="Main")
    again = Godown(business=godown.business, branch=godown.branch, name="main")

    with pytest.raises(ValidationError, match="already has a godown with this name"):
        again.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        again.save()


def test_bus_7_spaces_at_the_ends_of_a_godown_name_make_no_new_name():
    godown = GodownFactory(name="Main")
    again = Godown(business=godown.business, branch=godown.branch, name="Main  ")

    with pytest.raises(ValidationError, match="already has a godown with this name"):
        again.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        again.save()


def test_bus_7_two_branches_may_each_have_a_godown_of_the_same_name():
    godown = GodownFactory(name="Main")
    other = Godown(
        business=godown.business, branch=BranchFactory(business=godown.business), name="Main"
    )

    other.full_clean()
    other.save()


def test_bus_8_a_business_with_a_branch_is_never_deleted():
    business = BusinessFactory()

    with pytest.raises(ProtectedError):
        business.delete()


def test_bus_8_a_branch_with_a_godown_is_never_deleted():
    godown = GodownFactory()

    with pytest.raises(TypeError, match="never deleted"):
        godown.branch.delete()
