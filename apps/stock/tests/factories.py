"""Test data for stock (factory-boy, ADR-0015)."""

from decimal import Decimal

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.businesses.models import Godown
from apps.businesses.tests.factories import BranchRecordFactory, BusinessFactory, GodownFactory
from apps.core.tests.photos import two_colours
from apps.stock.models import (
    Category,
    CountChange,
    Item,
    ItemPhoto,
    NameChange,
    Price,
    PriceChange,
    Why,
)
from apps.stock.services import photo_sizes
from apps.users.tests.factories import UserFactory


class CategoryFactory(DjangoModelFactory):
    class Meta:
        model = Category

    business = factory.SubFactory(BusinessFactory)
    name = factory.Sequence(lambda n: f"Category {n}")
    sign = "package"
    # Past the places of make_categories(), so a test may use both.
    place = factory.Sequence(lambda n: n + 101)


class ItemFactory(DjangoModelFactory):
    """An item with no pieces yet. item_with() makes one with pieces."""

    class Meta:
        model = Item

    business = factory.SubFactory(BusinessFactory)
    category = factory.SubFactory(CategoryFactory, business=factory.SelfAttribute("..business"))
    name = factory.Sequence(lambda n: f"Item {n}")
    rent = Decimal("180.00")
    purchase_price = Decimal("3200.00")


#: One made-up photo in its two sizes, for every test that only needs a photo to be there.
SMALL, BIG = photo_sizes(two_colours())


class ItemPhotoFactory(DjangoModelFactory):
    class Meta:
        model = ItemPhoto

    business = factory.SubFactory(BusinessFactory)
    item = factory.SubFactory(ItemFactory, business=factory.SelfAttribute("..business"))
    small = SMALL
    big = BIG


class CountChangeFactory(BranchRecordFactory):
    """The first count of a new item, in the only godown of its branch."""

    class Meta:
        model = CountChange

    item = factory.SubFactory(ItemFactory, business=factory.SelfAttribute("..business_of_branch"))
    godown = factory.LazyAttribute(lambda change: godown_of(change.branch))
    pieces = 48
    why = Why.FIRST
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class PriceChangeFactory(DjangoModelFactory):
    class Meta:
        model = PriceChange

    business = factory.SubFactory(BusinessFactory)
    item = factory.SubFactory(ItemFactory, business=factory.SelfAttribute("..business"))
    price = Price.RENT
    old_amount = Decimal("150.00")
    new_amount = Decimal("180.00")
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class NameChangeFactory(DjangoModelFactory):
    class Meta:
        model = NameChange

    business = factory.SubFactory(BusinessFactory)
    item = factory.SubFactory(ItemFactory, business=factory.SelfAttribute("..business"))
    old_name = factory.Sequence(lambda n: f"Old name {n}")
    new_name = factory.SelfAttribute("item.name")
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


def godown_of(branch):
    """The branch's godown. A branch has one today."""
    godowns = Godown.objects.for_business(branch.business).for_branch(branch)
    return godowns.first() or GodownFactory(branch=branch)


def item_with(pieces, branch, **values):
    """An item that owns this many pieces in the branch's godown."""
    item = ItemFactory(business=branch.business, **values)
    CountChangeFactory(branch=branch, item=item, pieces=pieces)
    return item
