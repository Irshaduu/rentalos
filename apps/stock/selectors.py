"""Reading the stock: the list, an item, and where its pieces are (docs/ARCHITECTURE.md).

The rules: docs/rules/stock.md. `with_prices` is True only for a role that may see a purchase
price (STOCK-15); without it, nothing here reads one.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from difflib import get_close_matches
from itertools import accumulate, groupby

from django.db.models import F, Sum
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.text import tidy, words_of
from apps.stock.availability import (
    ShortDay,
    Standing,
    days_from,
    first_short_day,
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

#: The last day the item box shows, counted from today. A day typed into an address can be any
#: day, up to the last one Python knows.
DAYS_AHEAD = 730

#: Who has an item's pieces: those out first, then the bookings, then what did not come back whole.
HELD_ORDER = (HoldKind.OUT, HoldKind.BOOKED, HoldKind.MISSING, HoldKind.BROKEN)

#: How many items with nearly the same name show while a name is typed, and the words that say
#: nothing about an item.
SIMILAR_SHOWN = 3
SMALL_WORDS = {"and", "with", "the", "for"}

#: The longest name an item can have. What stands after it in a longer text is not looked at: each
#: word is compared with every item, so a long text would keep the server busy for seconds.
NAME_LENGTH = Item._meta.get_field("name").max_length


# ---------------------------------------------------------------------------
# The Stock list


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


@dataclass(frozen=True)
class Shelf:
    """A category with the items of it that the page shows."""

    category: Category
    rows: list

    @property
    def pieces(self):
        return sum(row.pieces for row in self.rows)


@dataclass(frozen=True)
class StockList:
    """The Stock list as one person asked for it."""

    #: Of the whole stock, whatever was searched.
    item_count: int
    piece_count: int
    #: What the stock was bought for, as far as the prices are known. None without prices, and
    #: while no price is known.
    bought_for: Decimal | None
    #: The items with no purchase price yet (STOCK-16). Empty without prices.
    no_price: list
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


def stock_list(business, branch, *, search="", category="", with_prices=False):
    """The items under their categories, in the one order of every list (STOCK-4), with their
    pieces in this branch.

    `category` is the key of a category as text. One that is not there shows them all.
    """
    items = list(_items(business, with_prices).order_by("category__place", Lower("name"), "pk"))
    owned = pieces_owned(business, branch, items)
    # Only what is gone shows here, and that has no end.
    holds = holds_of(business, branch, items, timezone.now())
    categories = list(Category.objects.for_business(business).order_by("place"))

    words = words_of(search)
    found = [item for item in items if _is_found(item, words)]
    picked = category if category in {str(one.pk) for one in categories} else ""
    shown = [item for item in found if picked in ("", str(item.category_id))]
    rows = [
        Row(
            item,
            owned[item.pk],
            missing=_held(holds[item.pk], HoldKind.MISSING),
            broken=_held(holds[item.pk], HoldKind.BROKEN),
        )
        for item in shown
    ]
    return StockList(
        item_count=len(items),
        piece_count=sum(owned.values()),
        bought_for=_bought_for(items, owned) if with_prices else None,
        no_price=[item for item in items if item.purchase_price is None] if with_prices else [],
        search=tidy(search),
        chips=_chips(categories, found, picked),
        shelves=[
            Shelf(shelf, list(on_it))
            for shelf, on_it in groupby(rows, key=lambda row: row.item.category)
        ],
        found_elsewhere=0 if shown else len(found),
    )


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
    if not known:
        return None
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
    """Whether every typed word is in the item's name or its category, in any order
    (STOCK-20)."""
    names = f"{item.name}\n{item.category.name}".casefold()
    return all(word in names for word in words)


def similar_items(business, name):
    """The items with nearly the same name as the one being typed, the nearest first
    (STOCK-3). A word counts when it is part of the item's name, or a slip away from a word
    of it. Two of the typed words must count, or the only one: half the stock is steel. Words of
    one or two letters, like the 6 and the ft of a size, say nothing alone."""
    typed = words_of(name[:NAME_LENGTH])
    words = [word for word in typed if len(word) > 2 and word not in SMALL_WORDS]
    if not words:
        return []

    def alike(item):
        theirs = words_of(item.name)
        return sum(
            word in item.name.casefold() or bool(get_close_matches(word, theirs, cutoff=0.8))
            for word in words
        )

    items = _items(business, with_prices=False).order_by(Lower("name"), "pk")
    scores = [(alike(item), item) for item in items]
    # Sorting keeps items with the same score by name.
    enough = min(2, len(words))
    near = sorted((pair for pair in scores if pair[0] >= enough), key=lambda pair: -pair[0])
    return [item for _score, item in near[:SIMILAR_SHOWN]]


# ---------------------------------------------------------------------------
# One item


@dataclass(frozen=True)
class CountRow:
    """A count change, with the pieces in stock after it."""

    change: CountChange
    after: int


@dataclass(frozen=True)
class ItemBox:
    """An item on one day: where its pieces are, who has them, and its changes."""

    item: Item
    day: date
    standing: Standing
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
    today = timezone.localdate(now)
    day = min(max(day or today, today), today + timedelta(days=DAYS_AHEAD))
    standing = standing_on(owned, holds, day, now)
    monday = day - timedelta(days=day.weekday())
    return ItemBox(
        item=item,
        day=day,
        standing=standing,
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
    """Every change of the item's name, newest first (STOCK-24)."""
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


def look_at_count(business, branch, item, *, pieces, taking, now):
    """What adding these pieces, or taking them out, would do."""
    owned, holds = _owned_and_holds(business, branch, item, now)
    standing = standing_at(owned, holds, now)
    after = owned - pieces if taking else owned + pieces
    too_many = taking and pieces > standing.in_godown
    warn = taking and pieces and not too_many
    return CountLook(
        standing=standing,
        broken=_held(standing.held_by, HoldKind.BROKEN),
        after=max(after, 0),
        too_many=too_many,
        short=first_short_day(after, holds, now) if warn else None,
    )
