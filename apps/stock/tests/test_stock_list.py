"""The Stock list and one item, as the pages read them (docs/rules/stock.md)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.businesses.tests.factories import BranchFactory, GodownFactory
from apps.stock.holds import HoldKind
from apps.stock.models import Category, Why
from apps.stock.selectors import find_item, item_box, stock_list, stock_on_day
from apps.stock.services import make_categories
from apps.stock.tests.factories import (
    CountChangeFactory,
    ItemFactory,
    PriceChangeFactory,
    item_with,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def categories(business):
    make_categories(business)
    return {one.name: one for one in Category.objects.for_business(business)}


@pytest.fixture
def stocked(branch, categories):
    """A small stock, made in no order."""
    vessels, counters = categories["Serving Vessels"], categories["Counters"]
    return {
        name: item_with(pieces, branch, name=name, category=category, purchase_price=price)
        for name, category, pieces, price in [
            ("Soup kettle, steel", vessels, 30, None),
            ("Chafing dish, steel", vessels, 160, Decimal("3200")),
            ("Juice counter", counters, 10, Decimal("22000.50")),
            ("buffet counter, 6 ft", counters, 30, Decimal("18000")),
        ]
    }


@pytest.fixture
def listed(business, branch, stocked):
    return lambda **asked: stock_list(business, branch, **asked)


def names(stock):
    return [[row.item.name for row in shelf.rows] for shelf in stock.shelves]


def test_stock_4_items_stand_under_their_categories_in_the_one_order(listed):
    stock = listed()

    assert [shelf.category.name for shelf in stock.shelves] == ["Counters", "Serving Vessels"]
    assert names(stock) == [
        ["buffet counter, 6 ft", "Juice counter"],
        ["Chafing dish, steel", "Soup kettle, steel"],
    ]


def test_stock_4_the_order_is_the_businesss_own_and_never_a_to_z(listed, branch, categories):
    for name in ("Premium", "Cloths"):
        item_with(1, branch, name=f"One of {name}", category=categories[name])

    stock = listed()

    in_order = ["Counters", "Serving Vessels", "Cloths", "Premium"]
    assert [shelf.category.name for shelf in stock.shelves] == in_order
    assert [chip.category.name for chip in stock.chips[1:]] == in_order


def test_stock_5_an_item_with_no_pieces_is_still_in_the_list(listed, stocked, branch):
    item = stocked["Juice counter"]
    CountChangeFactory(branch=branch, item=item, pieces=-10, why=Why.LOST)

    assert [row.pieces for row in listed().shelves[0].rows] == [30, 0]


def test_stock_6_the_list_counts_the_pieces_of_a_shelf_and_of_the_whole_stock(listed):
    stock = listed(search="steel")

    assert [shelf.pieces for shelf in stock.shelves] == [190]
    # The top of the page speaks of the whole stock, whatever is searched.
    assert (stock.item_count, stock.piece_count) == (4, 230)


def test_the_list_says_how_many_pieces_are_missing_or_broken(listed, stocked, hold_pieces):
    dish = stocked["Chafing dish, steel"]
    hold_pieces(dish, 2, HoldKind.MISSING)
    hold_pieces(dish, 1, HoldKind.BROKEN)
    hold_pieces(dish, 40, HoldKind.OUT)

    row, other = listed().shelves[1].rows

    assert (row.pieces, row.missing, row.broken) == (160, 2, 1)
    assert (other.missing, other.broken) == (0, 0)


def test_stock_15_without_prices_no_purchase_price_is_read(listed):
    with CaptureQueriesContext(connection) as queries:
        stock = listed()

    assert not [one for one in queries.captured_queries if "purchase_price" in one["sql"]]
    assert (stock.bought_for, stock.no_price) == (None, [])


def test_stock_15_with_prices_the_list_says_what_the_stock_was_bought_for(listed):
    assert listed(with_prices=True).bought_for == (
        160 * Decimal("3200") + 10 * Decimal("22000.50") + 30 * Decimal("18000")
    )


def test_stock_16_an_item_with_no_purchase_price_is_named(listed, stocked):
    assert listed(with_prices=True).no_price == [stocked["Soup kettle, steel"]]


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        pytest.param("steel dish", ["Chafing dish, steel"], id="any order"),
        pytest.param("DISH", ["Chafing dish, steel"], id="any capitals"),
        pytest.param(
            "vessels", ["Chafing dish, steel", "Soup kettle, steel"], id="the category's name"
        ),
        pytest.param("serving kettle", ["Soup kettle, steel"], id="the category and the name"),
        pytest.param("steel, kettle,", ["Soup kettle, steel"], id="with commas"),
        pytest.param("steel napkin", [], id="every word must match"),
    ],
)
def test_stock_20_the_search_finds_every_typed_word(listed, typed, found):
    assert [name for shelf in names(listed(search=typed)) for name in shelf] == found


def test_stock_20_the_chips_count_what_matches_in_each_category(listed, categories):
    chosen = str(categories["Counters"].pk)
    stock = listed(search="counter", category=chosen)

    all_of_them, *each = stock.chips
    assert (all_of_them.category, all_of_them.count, all_of_them.lit) == (None, 2, False)
    assert [(chip.category.name, chip.count, chip.lit) for chip in each] == [
        ("Counters", 2, True),
        ("Serving Vessels", 0, False),
        ("Cloths", 0, False),
        ("Premium", 0, False),
    ]


@pytest.mark.parametrize("category", ["", "not a key", "00000000-0000-0000-0000-000000000000"])
def test_stock_20_a_category_that_is_not_there_shows_them_all(listed, category):
    stock = listed(category=category)

    assert len(stock.shelves) == 2
    assert stock.chips[0].lit


def test_stock_21_a_match_in_another_category_is_said(listed, categories):
    chosen = str(categories["Counters"].pk)

    assert listed(search="kettle", category=chosen).found_elsewhere == 1
    assert listed(search="napkin", category=chosen).found_elsewhere == 0
    assert listed(search="juice", category=chosen).found_elsewhere == 0


def test_a_longer_list_makes_no_more_queries(
    listed, branch, categories, hold_pieces, django_assert_num_queries
):
    # The items, their counts and the categories. Each source adds its own one (ADR-0021).
    with django_assert_num_queries(3):
        listed(with_prices=True)

    for _ in range(5):
        item_with(3, branch, category=categories["Cloths"])

    with django_assert_num_queries(3):
        stock = listed(with_prices=True)
    assert stock.item_count == 9


# One item


def test_the_list_of_a_day_finds_the_same_items_as_the_stock_list(
    business, branch, listed, categories
):
    now = timezone.now()
    vessels = str(categories["Serving Vessels"].pk)

    for asked in ({}, {"search": "steel"}, {"search": "counter", "category": vessels}):
        stock, on_day = listed(**asked), stock_on_day(business, branch, now=now, **asked)

        assert names(on_day) == names(stock)
        assert on_day.chips == stock.chips
        assert on_day.found_elsewhere == stock.found_elsewhere


def test_avail_8_9_and_17_the_list_of_a_day_says_how_each_item_stands_on_it(
    business, branch, stocked, hold_pieces
):
    now = timezone.now()
    today = timezone.localdate(now)
    kettle, dish = stocked["Soup kettle, steel"], stocked["Chafing dish, steel"]
    hold_pieces(kettle, 32, HoldKind.OUT, ends=now + timedelta(days=2))
    hold_pieces(dish, 3, HoldKind.BROKEN)

    def on(day):
        # Whatever is searched, what is short is named.
        found = stock_on_day(business, branch, now=now, day=day, search="dish")
        ((row,),) = [shelf.rows for shelf in found.shelves]
        return found.day, row.broken, row.standing.available, [one.item for one in found.short]

    assert on(None) == on(today - timedelta(days=9)) == (today, 3, 157, [kettle])
    assert on(today + timedelta(days=5)) == (today + timedelta(days=5), 3, 157, [])
    assert on(date.max)[0] == today + timedelta(days=730)


def test_an_item_of_another_business_is_not_found(business):
    with pytest.raises(Http404):
        find_item(business, ItemFactory().pk)


@pytest.fixture
def boxed(business, branch, stocked):
    def ask(name="Chafing dish, steel", **asked):
        given = {"now": timezone.now()} | asked
        return item_box(business, branch, stocked[name].pk, **given)

    return ask


def test_the_item_box_says_where_the_pieces_are_and_who_has_them(boxed, stocked, hold_pieces):
    dish = stocked["Chafing dish, steel"]
    hold_pieces(dish, 10, HoldKind.BOOKED)
    hold_pieces(dish, 40, HoldKind.OUT)

    box = boxed()

    assert (box.standing.owned, box.standing.available) == (160, 110)
    assert [hold.kind for hold in box.held_by] == ["out", "booked"]


def test_the_item_box_shows_three_weeks_from_the_monday_of_its_day(boxed):
    now = timezone.now()
    today = timezone.localdate(now)

    box = boxed(now=now, day=today + timedelta(days=30))

    assert len(box.days) == 21
    assert box.days[0].date.weekday() == 0
    assert box.day in [day.date for day in box.days[:7]]
    assert [day.date for day in boxed(now=now).days if day.standing is None] == [
        today - timedelta(days=n) for n in range(today.weekday(), 0, -1)
    ]


def test_avail_11_the_item_box_of_a_past_day_shows_today(boxed):
    now = timezone.now()
    today = timezone.localdate(now)

    assert boxed(now=now, day=today - timedelta(days=3)).day == today
    assert boxed(now=now).day == today


def test_avail_11_the_item_box_of_a_day_too_far_ahead_shows_the_last_one(boxed):
    now = timezone.now()
    last = timezone.localdate(now) + timedelta(days=730)

    assert boxed(now=now, day=last).day == last
    assert boxed(now=now, day=last + timedelta(days=1)).day == last
    assert boxed(now=now, day=date.max).day == last


def test_the_item_box_counts_only_its_own_branch(business, stocked):
    second = GodownFactory(branch=BranchFactory(business=business)).branch
    dish = stocked["Chafing dish, steel"]

    box = item_box(business, second, dish.pk, now=timezone.now())

    assert (box.standing.owned, box.count_changes) == (0, [])


def test_stock_15_the_item_box_leaves_out_the_purchase_price_unless_asked(business, boxed, stocked):
    dish = stocked["Chafing dish, steel"]
    PriceChangeFactory(business=business, item=dish, price="purchase_price")

    assert "purchase_price" in boxed().item.get_deferred_fields()
    assert boxed().price_changes == []
    assert boxed(with_prices=True).item.purchase_price == Decimal("3200.00")
    assert len(boxed(with_prices=True).price_changes) == 1
