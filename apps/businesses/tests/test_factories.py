"""The test factories make records like real ones (apps/businesses/tests/factories.py)."""

import pytest

from apps.businesses.models import Branch
from apps.businesses.tests.factories import BranchFactory, BusinessFactory, GodownFactory

pytestmark = pytest.mark.django_db


def test_a_business_comes_with_its_first_branch():
    business = BusinessFactory()

    assert Branch.objects.for_business(business).count() == 1


def test_a_godown_given_nothing_gets_a_new_business_and_its_first_branch():
    godown = GodownFactory()

    assert list(Branch.objects.for_business(godown.business)) == [godown.branch]


def test_a_godown_given_only_its_business_goes_to_the_first_branch():
    business = BusinessFactory()

    godown = GodownFactory(business=business)

    assert godown.business == business
    assert godown.branch == Branch.objects.for_business(business).get()


def test_a_godown_given_only_its_branch_takes_the_branchs_business():
    branch = BranchFactory()

    godown = GodownFactory(branch=branch)

    assert godown.business == branch.business


def test_a_godown_given_both_takes_them_when_they_agree():
    business = BusinessFactory(first_branch=None)
    branch = BranchFactory(business=business)

    godown = GodownFactory(business=business, branch=branch)

    assert (godown.business, godown.branch) == (business, branch)


def test_a_godown_given_a_branch_of_another_business_is_refused_at_once():
    with pytest.raises(ValueError, match="belongs to another business"):
        GodownFactory(business=BusinessFactory(), branch=BranchFactory())
