"""Items and their categories (docs/rules/stock.md)."""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.businesses.tests.factories import BranchFactory, BusinessFactory, GodownFactory
from apps.core.tests.at_once import at_once
from apps.stock.models import Category, CountChange, Item, NameChange, Price, PriceChange, Why
from apps.stock.selectors import pieces_owned, price_changes, similar_items
from apps.stock.services import add_item, change_count, edit_item, make_categories
from apps.stock.tests.factories import (
    CategoryFactory,
    ItemFactory,
    PriceChangeFactory,
    item_with,
)
from apps.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def category(business):
    return CategoryFactory(business=business)


@pytest.fixture
def add(business, branch, person, category):
    """Adds an item as its form does, with any box changed by the test."""

    def send(key=None, **typed):
        boxes = {
            "name": "Chafing dish, steel",
            "category": category,
            "rent": Decimal("180"),
            "pieces": 48,
        } | typed
        return add_item(business, branch, key or uuid.uuid7(), person, **boxes)

    return send


def items_of(business):
    return Item.objects.for_business(business)


# Adding


def test_stock_1_an_item_is_added_with_its_first_count(add, business, branch, person):
    item, saved_now = add(purchase_price=Decimal("3200"))

    item.refresh_from_db()
    assert saved_now
    assert (item.rent, item.purchase_price) == (Decimal("180.00"), Decimal("3200.00"))
    first = CountChange.objects.for_business(business).for_branch(branch).get()
    assert (first.item, first.pieces, first.why, first.made_by) == (item, 48, Why.FIRST, person)
    connection.check_constraints()


def test_stock_1_the_purchase_price_may_be_empty(add):
    item, _saved_now = add()

    assert item.purchase_price is None


@pytest.mark.parametrize("box", ["rent", "purchase_price"])
@pytest.mark.parametrize("amount", [Decimal("0"), Decimal("-5")])
def test_stock_1_a_price_is_above_zero(add, business, box, amount):
    with pytest.raises(ValidationError) as refused:
        add(**{box: amount})

    assert list(refused.value.message_dict) == [box]
    assert not items_of(business).exists()


def test_stock_1_the_same_form_sent_twice_adds_one_item_and_counts_once(add, business, branch):
    key = uuid.uuid7()

    first, saved_now = add(key)
    second, saved_again = add(key)

    assert (saved_now, saved_again, second) == (True, False, first)
    assert pieces_owned(business, branch, [first]) == {first.pk: 48}


def test_stock_1_an_item_can_be_added_before_its_pieces_come(add, business, branch):
    item, _saved_now = add(pieces=0)

    assert pieces_owned(business, branch, [item]) == {item.pk: 0}
    assert not CountChange.objects.for_business(business).exists()


def test_stock_1_a_first_count_below_zero_saves_nothing(add, business):
    with pytest.raises(ValidationError):
        add(pieces=-3)

    assert not items_of(business).exists()


def test_stock_1_a_category_of_another_business_is_refused(add):
    with pytest.raises(ValidationError) as refused:
        add(category=CategoryFactory())

    assert refused.value.message_dict == {"category": ["This belongs to another business."]}


def test_stock_2_an_item_is_shared_and_its_pieces_are_counted_in_each_branch(add, business, branch):
    item, _saved_now = add(pieces=48)
    second = GodownFactory(branch=BranchFactory(business=business))

    assert pieces_owned(business, branch, [item]) == {item.pk: 48}
    assert pieces_owned(business, second.branch, [item]) == {item.pk: 0}


# Names


@pytest.mark.parametrize(
    "typed", ["Chafing dish, steel", "CHAFING DISH, STEEL", "  chafing   dish,  steel "]
)
def test_stock_3_a_name_is_used_once(add, business, typed):
    add()

    with pytest.raises(ValidationError) as refused:
        add(name=typed)

    assert refused.value.message_dict == {"name": ["The stock already has an item with this name."]}
    assert items_of(business).count() == 1


@pytest.mark.parametrize("unseen", ["\u200c", "\u200d", "\ufe0f", "\u034f", "\u3164"])
def test_stock_3_a_name_that_looks_the_same_is_the_same(add, business, rename, unseen):
    add()

    for typed in (f"Chafing dish, steel{unseen}", f"Chaf{unseen}ing dish, steel"):
        with pytest.raises(ValidationError) as refused:
            add(name=typed)
        assert list(refused.value.message_dict) == ["name"]
        with pytest.raises(ValidationError):
            rename(typed)

    assert items_of(business).filter(name__startswith="Chafing").count() == 1


@pytest.mark.parametrize(
    ("name", "typed"),
    [
        # Plate, with a joiner at its end, and one before its last sign.
        (
            "\u0d2a\u0d4d\u0d32\u0d47\u0d31\u0d4d\u0d31\u0d4d",
            "\u0d2a\u0d4d\u0d32\u0d47\u0d31\u0d4d\u0d31\u0d4d\u200d",
        ),
        (
            "\u0d2a\u0d4d\u0d32\u0d47\u0d31\u0d4d\u0d31\u0d4d",
            "\u0d2a\u0d4d\u0d32\u0d47\u0d31\u0d4d\u0d31\u200d\u0d4d",
        ),
        # Milk, with its last letter as phones write it now, and as older text does.
        ("\u0d2a\u0d3e\u0d7d", "\u0d2a\u0d3e\u0d32\u0d4d\u200d"),
    ],
    ids=["joiner at the end", "joiner before the sign", "older spelling"],
)
def test_stock_3_a_malayalam_name_that_looks_the_same_is_the_same(add, business, name, typed):
    add(name=name)

    with pytest.raises(ValidationError) as refused:
        add(name=typed)

    assert list(refused.value.message_dict) == ["name"]
    assert items_of(business).count() == 1


@pytest.mark.parametrize("unseen", ["\u200d", "\u3164"])
def test_stock_1_a_name_nobody_can_see_is_no_name(add, business, unseen):
    with pytest.raises(ValidationError) as refused:
        add(name=unseen)

    assert list(refused.value.message_dict) == ["name"]
    assert not items_of(business).exists()


@pytest.mark.parametrize("typed", ["CHAFING DISH", " Chafing dish ", "Chafing \t  dish"])
def test_stock_3_postgresql_refuses_a_second_one_too(business, typed):
    ItemFactory(business=business, name="Chafing dish")

    with pytest.raises(IntegrityError, match="stock_item_name_once"), transaction.atomic():
        ItemFactory(business=business, name=typed)


def test_stock_3_two_businesses_can_use_the_same_name(add):
    ItemFactory(name="Chafing dish, steel")

    assert add()[1]


def test_stock_3_a_name_is_kept_tidy(add):
    item, _saved_now = add(name="  Chafing   dish ")

    assert item.name == "Chafing dish"


@pytest.mark.django_db(transaction=True)
def test_stock_3_two_people_who_add_one_name_at_the_same_moment():
    branch = GodownFactory().branch
    category, person = CategoryFactory(business=branch.business), UserFactory()

    def add(key):
        return add_item(
            branch.business,
            branch,
            key,
            person,
            name="Chafing dish",
            category=category,
            rent=Decimal("180"),
            pieces=5,
        )

    answers = at_once(lambda: add(uuid.uuid7()), lambda: add(uuid.uuid7()))

    (refused,) = [answer for answer in answers if isinstance(answer, Exception)]
    assert refused.message_dict == {"name": ["The stock already has an item with this name."]}
    item = items_of(branch.business).get()
    assert pieces_owned(branch.business, branch, [item]) == {item.pk: 5}


@pytest.fixture
def rename(business, person):
    """Gives a new item this name, as its form does."""
    item = ItemFactory(business=business)
    return lambda name: edit_item(business, item.pk, person, changes={"name": name})


@pytest.mark.parametrize("way", ["add", "rename"])
def test_stock_3_a_name_taken_just_after_the_check_is_refused_beside_its_box(
    business, monkeypatch, request, way
):
    send = request.getfixturevalue(way)
    ItemFactory(business=business, name="Chafing dish")
    # The other save came after the check, so only PostgreSQL sees it.
    monkeypatch.setattr(Item, "full_clean", lambda self, **options: None)

    with pytest.raises(ValidationError) as refused:
        send(name="chafing dish")

    assert list(refused.value.message_dict) == ["name"]


def test_stock_3_a_taken_name_and_a_wrong_rent_are_said_together(add):
    add()

    with pytest.raises(ValidationError) as refused:
        add(rent=Decimal("0"))

    assert set(refused.value.message_dict) == {"name", "rent"}


def names(items):
    return [item.name for item in items]


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        pytest.param("chaf", ["Chafing dish, gold", "Chafing dish, steel"], id="half a word"),
        pytest.param("Chaffing", ["Chafing dish, gold", "Chafing dish, steel"], id="a slip"),
        pytest.param(
            "Steel chafing dish",
            ["Chafing dish, steel", "Chafing dish, gold"],
            id="the nearest first",
        ),
        pytest.param("6 ft", [], id="a size alone says nothing"),
        pytest.param("", [], id="nothing typed"),
        pytest.param("Napkin", [], id="nothing like it"),
    ],
)
def test_stock_3_items_with_nearly_the_same_name_show(business, typed, found):
    for name in ("Chafing dish, steel", "Buffet counter, 6 ft", "Chafing dish, gold"):
        ItemFactory(business=business, name=name)
    ItemFactory(name="Chafing dish of another business")

    assert names(similar_items(business, typed)) == found


@pytest.mark.parametrize(
    "typed", ["Water jug, steel", "Table fan with stand, large", "Stand for the lamp"]
)
def test_stock_3_one_shared_word_of_many_is_not_nearly_the_same(business, typed):
    for name in ("Chafing dish, steel", "Uruli, brass, large", "Tray with the lid for the oven"):
        ItemFactory(business=business, name=name)

    assert similar_items(business, typed) == []


def test_stock_3_a_text_too_long_for_a_name_is_looked_at_only_as_far_as_a_name_goes(business):
    ItemFactory(business=business, name="Chafing dish")

    assert names(similar_items(business, "Chafing dish " + "a" * 5000)) == ["Chafing dish"]
    assert similar_items(business, "a" * 100 + " Chafing dish") == []


def test_stock_3_only_the_nearest_few_show(business):
    for size in range(5):
        ItemFactory(business=business, name=f"Brass uruli, {size} inch")

    assert len(similar_items(business, "Brass uruli")) == 3


# Categories


def test_stock_4_a_business_gets_its_categories_in_their_order():
    business = BusinessFactory()

    make_categories(business)

    found = Category.objects.for_business(business).order_by("place")
    assert [(one.name, one.sign) for one in found] == [
        ("Counters", "counter"),
        ("Serving Vessels", "chafing-dish"),
        ("Cloths", "cloth"),
        ("Premium", "lamp"),
    ]


def test_stock_4_making_them_again_changes_nothing():
    business = BusinessFactory()

    make_categories(business)
    make_categories(business)

    assert Category.objects.for_business(business).count() == 4


# Never deleted


def test_stock_5_an_item_with_no_pieces_left_stays_and_cannot_be_deleted(business, branch, person):
    item = item_with(5, branch)
    change_count(business, branch, uuid.uuid7(), person, item=item, pieces=5, why=Why.LOST)

    assert pieces_owned(business, branch, [item]) == {item.pk: 0}
    with pytest.raises(TypeError, match="never deleted"):
        item.delete()
    assert items_of(business).get() == item


# Editing


def test_an_edit_changes_only_the_boxes_it_was_given(business, person, category):
    item = ItemFactory(business=business, name="Tray")

    edit_item(business, item.pk, person, changes={"name": " Steel  tray ", "category": category})

    item.refresh_from_db()
    assert (item.name, item.category, item.rent) == ("Steel tray", category, Decimal("180.00"))
    assert price_changes(business, item, with_prices=True) == []


def test_an_edit_with_nothing_changed_is_fine(business, person):
    item = ItemFactory(business=business)

    assert edit_item(business, item.pk, person, changes={}) == item


def names_kept(business):
    """Every new name of the business's items, oldest first."""
    changes = NameChange.objects.for_business(business).order_by("made_at", "pk")
    return [(row.item, row.old_name, row.new_name, row.made_by) for row in changes]


def test_stock_24_every_new_name_is_kept_with_what_it_was(business, person):
    dish = ItemFactory(business=business, name="Chafing dish, steel")
    tray = ItemFactory(business=business, name="Tray")
    other = UserFactory()

    edit_item(business, dish.pk, person, changes={"name": "Old dish"})
    edit_item(business, tray.pk, person, changes={"name": "Round tray"})
    edit_item(business, dish.pk, other, changes={"name": "old dish", "rent": Decimal("200")})

    assert names_kept(business) == [
        (dish, "Chafing dish, steel", "Old dish", person),
        (tray, "Tray", "Round tray", person),
        (dish, "Old dish", "old dish", other),
    ]


def test_stock_24_the_same_name_and_a_refused_one_are_no_change(business, person):
    item = ItemFactory(business=business, name="Tray")

    edit_item(business, item.pk, person, changes={"name": " Tray ", "rent": Decimal("200")})
    with pytest.raises(ValidationError):
        edit_item(business, item.pk, person, changes={"name": ""})

    assert names_kept(business) == []


def test_an_item_can_get_its_own_name_in_other_letters(business, person):
    item = ItemFactory(business=business, name="tray")

    assert edit_item(business, item.pk, person, changes={"name": "Tray"}).name == "Tray"


def test_stock_3_an_edit_cannot_take_the_name_of_another_item(business, person):
    ItemFactory(business=business, name="Tray")
    item = ItemFactory(business=business, name="Bucket")

    with pytest.raises(ValidationError) as refused:
        edit_item(business, item.pk, person, changes={"name": "TRAY"})

    assert list(refused.value.message_dict) == ["name"]


def test_an_item_of_another_business_is_not_found(business, person):
    with pytest.raises(Http404):
        edit_item(business, ItemFactory().pk, person, changes={"name": "Ours now"})


def test_an_edit_takes_only_what_an_edit_may_change(business, person):
    item = ItemFactory(business=business)

    with pytest.raises(ValueError, match="business"):
        edit_item(business, item.pk, person, changes={"business": BusinessFactory()})


# Rent and purchase price


@pytest.mark.parametrize("price", Price.values)
def test_stock_14_every_change_of_a_price_is_kept(business, person, price):
    item = ItemFactory(business=business, rent=Decimal("100"), purchase_price=Decimal("100"))

    edit_item(business, item.pk, person, changes={price: Decimal("120")})
    edit_item(business, item.pk, person, changes={price: Decimal("150.50")})

    newest, first = price_changes(business, item, with_prices=True)
    assert (first.old_amount, first.new_amount) == (Decimal("100.00"), Decimal("120.00"))
    assert (newest.old_amount, newest.new_amount) == (Decimal("120.00"), Decimal("150.50"))
    assert {(one.price, one.made_by) for one in (newest, first)} == {(price, person)}
    item.refresh_from_db()
    assert getattr(item, price) == Decimal("150.50")


@pytest.mark.django_db(transaction=True)
def test_stock_14_two_changes_of_a_rent_at_the_same_moment_follow_each_other():
    business, person = BusinessFactory(), UserFactory()

    def change(item, rent):
        return lambda: edit_item(business, item.pk, person, changes={"rent": Decimal(rent)})

    # Which one comes first is left to chance, so a few pairs run.
    for _ in range(3):
        item = ItemFactory(business=business, rent=Decimal("100"))
        answers = at_once(change(item, "120"), change(item, "150"))

        assert not [answer for answer in answers if isinstance(answer, Exception)]
        newest, first = price_changes(business, item)
        assert first.old_amount == Decimal("100")
        assert newest.old_amount == first.new_amount


def test_stock_14_the_same_price_sent_again_is_no_change(business, person):
    item = ItemFactory(business=business, rent=Decimal("180.00"))

    edit_item(business, item.pk, person, changes={"rent": Decimal("180")})

    assert price_changes(business, item, with_prices=True) == []


def test_stock_14_an_empty_purchase_price_can_be_set_and_emptied(business, person):
    item = ItemFactory(business=business, purchase_price=None)

    edit_item(business, item.pk, person, changes={"purchase_price": Decimal("3200")})
    edit_item(business, item.pk, person, changes={"purchase_price": None})

    emptied, was_set = price_changes(business, item, with_prices=True)
    assert (was_set.old_amount, was_set.new_amount) == (None, Decimal("3200.00"))
    assert (emptied.old_amount, emptied.new_amount) == (Decimal("3200.00"), None)


@pytest.mark.parametrize("rent", [None, Decimal("0")])
def test_stock_14_a_refused_rent_changes_and_keeps_nothing(business, person, rent):
    item = ItemFactory(business=business)

    with pytest.raises(ValidationError) as refused:
        edit_item(business, item.pk, person, changes={"rent": rent})

    assert list(refused.value.message_dict) == ["rent"]
    item.refresh_from_db()
    assert item.rent == Decimal("180.00")
    assert not PriceChange.objects.for_business(business).exists()


@pytest.mark.parametrize(
    "wrong",
    [
        {"price": Price.RENT, "old_amount": None},
        {"price": Price.RENT, "new_amount": None},
        {"price": Price.PURCHASE_PRICE, "old_amount": None, "new_amount": None},
        {"price": "cost"},
    ],
)
def test_stock_14_postgresql_refuses_a_price_change_that_says_nothing(wrong):
    with pytest.raises(IntegrityError, match="has_its_amounts"), transaction.atomic():
        PriceChangeFactory(**wrong)


def test_stock_15_the_changes_of_the_purchase_price_are_left_out_unless_asked(business):
    item = ItemFactory(business=business)
    rent = PriceChangeFactory(business=business, item=item, price=Price.RENT)
    bought = PriceChangeFactory(business=business, item=item, price=Price.PURCHASE_PRICE)

    assert price_changes(business, item) == [rent]
    assert price_changes(business, item, with_prices=True) == [bought, rent]
