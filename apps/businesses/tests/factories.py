"""Test data for businesses (factory-boy, ADR-0015)."""

import factory
from factory.django import DjangoModelFactory

from apps.businesses.models import Branch, Business, Godown


class BusinessFactory(DjangoModelFactory):
    """A business with its first branch, like a real one."""

    class Meta:
        model = Business
        # The first branch saves itself; the business needs no second save.
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Business {n}")
    first_branch = factory.RelatedFactory(
        "apps.businesses.tests.factories.BranchFactory", factory_related_name="business"
    )


class BranchFactory(DjangoModelFactory):
    class Meta:
        model = Branch

    # With no business given, the branch being made is its business's first.
    business = factory.SubFactory(BusinessFactory, first_branch=None)
    name = factory.Sequence(lambda n: f"Branch {n}")


class BranchRecordFactory(DjangoModelFactory):
    """The base of a factory whose record belongs to a branch (BUS-2).

    Give it a business, a branch, or both. Given only a business, the record goes to that
    business's first branch; given only a branch, it takes the branch's business.
    """

    class Meta:
        abstract = True
        # The business a test gives is a parameter, not the field: the record's own
        # business is always read from its branch, so the two can never differ.
        rename = {"business_of_branch": "business"}

    class Params:
        business = None

    branch = factory.Maybe(
        "business",
        yes_declaration=factory.LazyAttribute(lambda record: first_branch(record.business)),
        no_declaration=factory.SubFactory(BranchFactory),
    )
    business_of_branch = factory.LazyAttribute(
        lambda record: business_of(record.branch, given=record.business)
    )


class GodownFactory(BranchRecordFactory):
    """A godown in a branch of its business (BUS-3)."""

    class Meta:
        model = Godown

    name = factory.Sequence(lambda n: f"Godown {n}")


def first_branch(business):
    """The business's first branch, where its records go today."""
    return Branch.objects.for_business(business).first() or BranchFactory(business=business)


def business_of(branch, *, given):
    """The branch's business. A test that also gave a business must give the same one."""
    if given is not None and given != branch.business:
        raise ValueError(f"{branch} belongs to another business than {given}.")
    return branch.business
