"""What holds pieces is asked from the apps above (apps/stock/holds.py, ADR-0021)."""

import pytest
from django.utils import timezone

from apps.stock.holds import holds_of
from apps.stock.tests.factories import ItemFactory

pytestmark = pytest.mark.django_db


def test_the_holds_come_by_item_and_only_for_the_items_asked(business, branch, hold_pieces):
    dish, tray, other = (ItemFactory(business=business) for _ in range(3))
    hold_pieces(dish, 2)
    hold_pieces(dish, 3)
    hold_pieces(other, 9)

    found = holds_of(business, branch, [dish, tray], timezone.now())

    assert [hold.pieces for hold in found[dish.pk]] == [2, 3]
    assert found[tray.pk] == []
    assert found[other.pk] == []
