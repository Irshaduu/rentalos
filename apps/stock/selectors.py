"""Reading the stock: the list, an item, and where its pieces are (docs/ARCHITECTURE.md).

The rules: docs/rules/stock.md. `with_prices` is True only for a role that may see a purchase
price (STOCK-15); without it, nothing here reads one.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import accumulate, groupby

from django.db.models import F, Sum
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.searches import is_found, nearly_same
from apps.core.text import tidy, words_of
from apps.stock.availability import (
    ShortDay,
    Standing,
    days_from,
    first_short_day,
    is_red_on_a_booking,
    short_but_for_today,
    standing_at,
    standing_on,
)
from apps.stock.holds import HoldKind, holds_of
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

#: How many days the item box shows: whole weeks, from a Monday.
DAYS_SHOWN = 21

#: The last day that can be picked, counted from today (AVAIL-11). A day typed into an address can
#: be any day, up to the last one Python knows.
DAYS_AHEAD = 730

#: Who has an item's pieces: those out first, then the bookings, then what did not come back whole.
HELD_ORDER = (HoldKind.OUT, HoldKind.BOOKED, HoldKind.MISSING, HoldKind.BROKEN)

#: How many items with nearly the same name show while a name is typed.
SIMILAR_SHOWN = 3

#: The longest name an item can have. What stands after it in a longer text is not looked at: each
#: word is compared with every item, so a long text would keep the server busy for seconds.
NAME_LENGTH = Item._meta.get_field("name").max_length


# ---------------------------------------------------------------------------
# The Stock list, and the same list on one day


@dataclass(frozen=True)
class Chip:
    """A category to pick, or all of them, with how many items match the search."""

    #: The key of the category as text, or "" for all of them.
    key: str
    #: None for all of them: the page says it in its own word.
    category: Category | None
    count: int
    lit: bool


@dataclass(frozen=True)
class Row:
    item: Item
    pieces: int
    missing: int
    broken: int


@dataclass(frozen=True, kw_only=True)
class OnADay:
    """How an item stands on a day, at its busiest moment."""

    item: Item
    standing: Standing
    #: The pieces that are short, but for those of a load due back earlier today (AVAIL-19).
    short: int

    @property
    def due_today(self):
        """The other short pieces: they come any moment, with a load that is not counted yet."""
        return self.standing.short - self.short


@dataclass(frozen=True, kw_only=True)
class DayRow(OnADay):
    """An item on a list, with where its pieces are on a day."""

    missing: int
    broken: int


@dataclass(frozen=True)
class Shelf:
    """A category with the items of it that the page shows."""

    category: Category
    rows: list

    @property
    def pieces(self):
        return sum(row.pieces for row in self.rows)


@dataclass(frozen=True, kw_only=True)
class FoundItems:
    """The items that one person asked for, under their categories."""

    #: Of the whole stock, whatever was searched.
    item_count: int
    search: str
    chips: list
    shelves: list
    #: How many items match in other categories, when none does in the chosen one (STOCK-21).
    found_elsewhere: int

    @property
    def picked(self):
        """The chosen category, or None for all of them."""
        return next(chip.category for chip in self.chips if chip.lit)

    @property
    def shown_count(self):
        return sum(len(shelf.rows) for shelf in self.shelves)


@dataclass(frozen=True, kw_only=True)
class StockList(FoundItems):
    """The Stock list as one person asked for it."""

    #: Of the whole stock, whatever was searched.
    piece_count: int
    #: What the stock was bought for, as far as the prices are known. None without prices.
    bought_for: Decimal | None
    #: The items with no purchase price yet (STOCK-16). Empty without prices.
    no_price: list
    #: Whether we own pieces of those. They are in no sum, so the stock was bought for more.
    bought_for_more: bool


@dataclass(frozen=True, kw_only=True)
class StockOnDay(FoundItems):
    """What is available of every item on one day, as one person asked for it."""

    day: date
    #: The rows of every item that is short on the day, whatever was searched (AVAIL-17), and of
    #: every one that waits for a load due back earlier today (AVAIL-19).
    short: list
    due_today: list


def stock_list(business, branch, *, search="", category="", with_prices=False):
    """The items under their categories, in the one order of every list (STOCK-4), with their
    pieces in this branch.

    `category` is the key of a category as text. One that is not there shows them all.
    """
    items, owned, holds = _whole_stock(business, branch, timezone.now(), with_prices=with_prices)
    rows = [
        Row(
            item,
            owned[item.pk],
            # Only what is gone shows here, and that has no end.
            missing=_held(holds[item.pk], HoldKind.MISSING),
            broken=_held(holds[item.pk], HoldKind.BROKEN),
        )
        for item in items
    ]
    no_price = [item for item in items if item.purchase_price is None] if with_prices else []
    return StockList(
        piece_count=sum(owned.values()),
        bought_for=_bought_for(items, owned) if with_prices else None,
        no_price=no_price,
        bought_for_more=any(owned[item.pk] for item in no_price),
        **_found(business, rows, search, category),
    )


def stock_on_day(business, branch, *, now, day=None, search="", category=""):
    """The same list, with where the pieces of each item are on a day at its busiest moment
    (AVAIL-8, AVAIL-9). The day is today when none is given, and the nearest one that can be picked
    for any other (AVAIL-11)."""
    items, owned, holds = _whole_stock(business, branch, now)
    day = day_to_pick(day, now)
    rows = []
    for item in items:
        standing = standing_on(owned[item.pk], holds[item.pk], day, now)
        rows.append(
            DayRow(
                item=item,
                standing=standing,
                short=short_but_for_today(owned[item.pk], holds[item.pk], day, now),
                missing=_held(standing.held_by, HoldKind.MISSING),
                broken=_held(standing.held_by, HoldKind.BROKEN),
            )
        )
    return StockOnDay(
        day=day,
        short=[row for row in rows if row.short],
        due_today=[row for row in rows if row.due_today],
        **_found(business, rows, search, category),
    )


def day_to_pick(day, now):
    """The nearest day that can be picked (AVAIL-11), or today when none is given."""
    today = timezone.localdate(now)
    return min(max(day or today, today), last_day_to_pick(now))


def last_day_to_pick(now):
    return timezone.localdate(now) + timedelta(days=DAYS_AHEAD)


def _whole_stock(business, branch, now, *, with_prices=False):
    """Every item in the one order of every list (STOCK-4), with the pieces of it in this branch,
    and what holds them."""
    items = list(_items(business, with_prices).order_by("category__place", Lower("name"), "pk"))
    return items, pieces_owned(business, branch, items), holds_of(business, branch, items, now)


def _found(business, rows, search, category):
    """The rows that match the search, in the chosen category (STOCK-20, STOCK-21): what both lists
    say about them."""
    categories = categories_of(business)
    words = words_of(search)
    found = [row for row in rows if _is_found(row.item, words)]
    picked = category if category in {str(one.pk) for one in categories} else ""
    shown = [row for row in found if picked in ("", str(row.item.category_id))]
    return {
        "item_count": len(rows),
        "search": tidy(search),
        "chips": _chips(categories, [row.item for row in found], picked),
        "shelves": [
            Shelf(shelf, list(on_it))
            for shelf, on_it in groupby(shown, key=lambda row: row.item.category)
        ],
        "found_elsewhere": 0 if shown else len(found),
    }


def _items(business, with_prices):
    # Only the key of the photo, which makes its address: never item.photo, which reads its bytes
    # (STOCK-18). components/tile.html shows it.
    items = (
        Item.objects.for_business(business)
        .select_related("category")
        .annotate(photo_key=F("photo__pk"))
    )
    return items if with_prices else items.defer("purchase_price")


def _held(holds, kind):
    return sum(hold.pieces for hold in holds if hold.kind == kind)


def _bought_for(items, owned):
    known = [item for item in items if item.purchase_price is not None]
    return sum((owned[item.pk] * item.purchase_price for item in known), Decimal("0"))


def _chips(categories, found, picked):
    counts = [sum(item.category_id == one.pk for item in found) for one in categories]
    return [
        Chip("", None, len(found), lit=not picked),
        *[
            Chip(str(one.pk), one, count, lit=picked == str(one.pk))
            for one, count in zip(categories, counts, strict=True)
        ],
    ]


def _is_found(item, words):
    """By the item's name and its category (STOCK-20)."""
    return is_found(words, (item.name, item.category.name))


def items_to_pick(business, search):
    """The items that match a search, to add to an estimate, in the one order of every list. Never
    with a purchase price (STOCK-15), and none until something is typed."""
    words = words_of(search)
    if not words:
        return []
    items = _items(business, with_prices=False)
    in_order = items.order_by("category__place", Lower("name"), "pk")
    return [item for item in in_order if _is_found(item, words)]


def items_by_key(business, keys):
    """These items of the business by their keys, with no purchase price. One that is not there is
    left out."""
    return {item.pk: item for item in _items(business, with_prices=False).filter(pk__in=keys)}


def items_with_no_price(business):
    """The items whose purchase price is not known yet, in the one order of every list. A broken
    piece of one cannot be charged (BILL-9)."""
    items = _items(business, with_prices=True).filter(purchase_price=None)
    return list(items.order_by("category__place", Lower("name"), "pk"))


def categories_of(business):
    """The categories in the order of every list (STOCK-4)."""
    return list(Category.objects.for_business(business).order_by("place"))


def similar_items(business, name):
    """The items with nearly the same name as the one being typed, the nearest first
    (STOCK-3)."""
    items = _items(business, with_prices=False).order_by(Lower("name"), "pk")
    return nearly_same(name[:NAME_LENGTH], items)[:SIMILAR_SHOWN]


# ---------------------------------------------------------------------------
# One item


@dataclass(frozen=True)
class CountRow:
    """A count change, with the pieces in stock after it."""

    change: CountChange
    after: int


@dataclass(frozen=True, kw_only=True)
class ItemBox(OnADay):
    """An item on one day: where its pieces are, who has them, and its changes."""

    day: date
    #: What holds pieces at the day's busiest moment, in HELD_ORDER.
    held_by: list
    days: list
    count_changes: list
    price_changes: list
    name_changes: list


def find_item(business, key, *, with_prices=False):
    """This business's item, or not found."""
    return get_object_or_404(_items(business, with_prices), pk=key)


def saved_item(business, key):
    """The item this form already added, or None. A page looks before it checks a form that comes
    again, because its name would be refused as taken (docs/ARCHITECTURE.md, Saving once)."""
    return _items(business, with_prices=True).filter(pk=key).first()


def photo_bytes(business, key, size):
    """The JPEG of one size of a photo, "small" or "big", or not found."""
    photo = get_object_or_404(ItemPhoto.objects.for_business(business).only(size), pk=key)
    return bytes(getattr(photo, size))


def first_count(business, branch, item):
    """How many pieces the item was added with."""
    changes = CountChange.objects.for_business(business).for_branch(branch)
    first = changes.filter(item=item, why=Why.FIRST).first()
    return first.pieces if first else 0


def saved_count_change(business, branch, item, key):
    """The change of this item's count that this form already saved, or None."""
    changes = CountChange.objects.for_business(business).for_branch(branch)
    return changes.filter(item=item, pk=key).first()


def item_box(business, branch, key, *, now, day=None, with_prices=False):
    """One item on a day, today when none is given. A past day shows today, because
    availability is about what can still be promised, and a day too far ahead shows the last
    one (AVAIL-11)."""
    item = find_item(business, key, with_prices=with_prices)
    owned, holds = _owned_and_holds(business, branch, item, now)
    day = day_to_pick(day, now)
    standing = standing_on(owned, holds, day, now)
    monday = day - timedelta(days=day.weekday())
    return ItemBox(
        item=item,
        day=day,
        standing=standing,
        short=short_but_for_today(owned, holds, day, now),
        held_by=sorted(standing.held_by, key=lambda h: (HELD_ORDER.index(h.kind), h.starts)),
        days=days_from(owned, holds, monday, DAYS_SHOWN, now),
        count_changes=count_changes(business, branch, item),
        price_changes=price_changes(business, item, with_prices=with_prices),
        name_changes=name_changes(business, item),
    )


def pieces_owned(business, branch, items):
    """How many pieces of each item this branch owns, by the key of the item: the sum of its
    count changes, and never a number of its own (STOCK-6)."""
    sums = (
        CountChange.objects.for_business(business)
        .for_branch(branch)
        .filter(item__in=items)
        .values_list("item")
        .annotate(Sum("pieces"))
    )
    return {item.pk: 0 for item in items} | dict(sums)


def more_than_owned(business, branch, taken):
    """The items of which more pieces are taken than this branch owns, each with how many are
    missing from its count. `taken` is how many pieces of each item. A load can have left with more
    than the count says is there (GODOWN-8), and a count never goes below 0 (STOCK-6)."""
    owned = pieces_owned(business, branch, taken)
    return {
        item: pieces - owned[item.pk] for item, pieces in taken.items() if pieces > owned[item.pk]
    }


def _owned_and_holds(business, branch, item, now):
    owned = pieces_owned(business, branch, [item])[item.pk]
    return owned, holds_of(business, branch, [item], now)[item.pk]


def count_changes(business, branch, item):
    """Every change to the item's count, newest first, with the pieces in stock after each
    (STOCK-11)."""
    changes = list(
        CountChange.objects.for_business(business)
        .for_branch(branch)
        .filter(item=item)
        .select_related("made_by")
        .order_by("made_at", "pk")
    )
    after = accumulate(change.pieces for change in changes)
    return [CountRow(*pair) for pair in zip(changes, after, strict=True)][::-1]


def price_changes(business, item, *, with_prices=False):
    """Every change of the item's rent, newest first, and of its purchase price for a role
    that may see it (STOCK-14, STOCK-15)."""
    changes = PriceChange.objects.for_business(business).filter(item=item)
    if not with_prices:
        changes = changes.filter(price=Price.RENT)
    return list(changes.select_related("made_by").order_by("-made_at", "-pk"))


def name_changes(business, item):
    """Every new name of the item, newest first, so each older name can be found (STOCK-24)."""
    changes = NameChange.objects.for_business(business).filter(item=item)
    return list(changes.select_related("made_by").order_by("-made_at", "-pk"))


@dataclass(frozen=True)
class CountLook:
    """What a change of the count would do, shown before it is saved."""

    #: Where the pieces are now.
    standing: Standing
    #: The broken ones among them. They leave the stock with their final bill, never here.
    broken: int
    after: int
    #: More than is in the godown now, so it cannot be saved (STOCK-9).
    too_many: bool
    #: The first day it leaves short. It can still be saved (STOCK-10).
    short: ShortDay | None
    #: Whether Home then shows a booking of it in red (AVAIL-17).
    red_on_home: bool


def look_at_count(business, branch, item, *, pieces, taking, now):
    """What adding these pieces, or taking them out, would do."""
    owned, holds = _owned_and_holds(business, branch, item, now)
    standing = standing_at(owned, holds, now)
    after = owned - pieces if taking else owned + pieces
    too_many = taking and pieces > standing.in_godown
    warn = taking and pieces and not too_many
    short = first_short_day(after, holds, now) if warn else None
    return CountLook(
        standing=standing,
        broken=_held(standing.held_by, HoldKind.BROKEN),
        after=max(after, 0),
        too_many=too_many,
        short=short,
        red_on_home=short is not None and is_red_on_a_booking(after, holds, now),
    )
