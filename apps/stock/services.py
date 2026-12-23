"""Changes to the stock: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/stock.md.
"""

from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.businesses.models import Godown
from apps.businesses.services import save_once
from apps.core.text import tidy
from apps.stock.models import (
    NAME_TAKEN,
    PICKED_IN,
    PICKED_OUT,
    Category,
    CountChange,
    Item,
    Price,
    PriceChange,
    Why,
)
from apps.stock.selectors import standing_now

#: The categories of a new business, in their order, each with its icon (STOCK-4). They are
#: saved as records, so they are written in the one language of the business's own data.
CATEGORIES = (
    ("Counters", "counter"),
    ("Serving Vessels", "chafing-dish"),
    ("Cloths", "cloth"),
    ("Premium", "lamp"),
)

#: What edit_item() may change.
EDITABLE = {"name", "category", *Price.values}


def make_categories(business):
    """Makes the categories of a new business. A second time changes nothing."""
    Category.objects.for_business(business).bulk_create(
        [
            Category(business=business, name=name, sign=sign, place=place)
            for place, (name, sign) in enumerate(CATEGORIES, start=1)
        ],
        ignore_conflicts=True,
    )


@contextmanager
def _name_refused_beside_its_box():
    """Two people can type one name at the same moment. The check before saving then finds
    nothing, and PostgreSQL refuses the second."""
    try:
        yield
    except IntegrityError as error:
        if error.__cause__.diag.constraint_name != "stock_item_name_once":
            raise
        raise ValidationError({"name": NAME_TAKEN}) from None


def _refuse_a_taken_name(business, key, name):
    same = Item.objects.for_business(business).filter(name__iexact=name).exclude(pk=key)
    if same.exists():
        raise ValidationError({"name": NAME_TAKEN})


@_name_refused_beside_its_box()
@transaction.atomic
def add_item(business, branch, key, by, *, name, category, rent, pieces, purchase_price=None):
    """Adds an item with its first count, under the key its form was opened with (STOCK-1).

    Answers with the item and whether this call saved it: the same form sent twice adds one
    item, and counts its pieces once. With no pieces yet, there is no count to write.
    """
    name = tidy(name)
    _refuse_a_taken_name(business, key, name)
    item, saved_now = save_once(
        Item(
            id=key,
            business=business,
            name=name,
            category=category,
            rent=rent,
            purchase_price=purchase_price,
        )
    )
    if saved_now and pieces:
        first = CountChange(
            business=business,
            branch=branch,
            godown=_godown_of(business, branch),
            item=item,
            pieces=pieces,
            why=Why.FIRST,
            made_by=by,
            made_at=timezone.now(),
        )
        first.full_clean()
        first.save()
    return item, saved_now


@_name_refused_beside_its_box()
@transaction.atomic
def edit_item(business, key, by, *, changes):
    """Changes an item: its name, category, rent or purchase price.

    `changes` holds only the boxes this person changed, so two people never undo each other's
    work. A form holds only the boxes its role may change (ROLE-9). A new rent or purchase
    price keeps what it was, who and when (STOCK-14), and touches no saved line (STOCK-13).
    """
    if unknown := changes.keys() - EDITABLE:
        raise ValueError(f"An item's {', '.join(sorted(unknown))} cannot be changed here.")
    item = lock_items(business, [key])[key]
    old = {price: getattr(item, price) for price in Price.values}
    for column, value in changes.items():
        setattr(item, column, tidy(value) if column == "name" else value)
    if "name" in changes:
        _refuse_a_taken_name(business, key, item.name)
    item.full_clean()
    item.save(update_fields=list(changes))

    now = timezone.now()
    for price in Price.values:
        if getattr(item, price) != old[price]:
            PriceChange(
                business=business,
                item=item,
                price=price,
                old_amount=old[price],
                new_amount=getattr(item, price),
                made_by=by,
                made_at=now,
            ).save()
    return item


@transaction.atomic
def change_count(business, branch, key, by, *, item, pieces, why, note=""):
    """Adds pieces to an item, or takes them out, for a reason a person picks (STOCK-7).

    `pieces` is how many, above 0; the reason says which way. Answers with the count change
    and whether this call saved it: the same form sent twice counts once. Only pieces that are
    in the godown now can be taken out (STOCK-9). A booking left short does not stop it: the
    page warned first, through look_at_count() (STOCK-10).
    """
    if why not in PICKED_IN + PICKED_OUT:
        raise ValueError(f"{why!r} is not a reason a person picks.")
    # Two changes meet here, so the second sees the count of the first (STOCK-12).
    lock_items(business, [item.pk])
    now = timezone.now()
    taking = why in PICKED_OUT
    before = standing_now(business, branch, item, now)
    change, saved_now = save_once(
        CountChange(
            id=key,
            business=business,
            branch=branch,
            godown=_godown_of(business, branch),
            item=item,
            pieces=-pieces if taking else pieces,
            why=why,
            note=tidy(note),
            made_by=by,
            made_at=now,
        ),
        parent="item",
    )
    # After saving, because only then a repeat is known. The refusal takes the row back.
    if saved_now and taking and pieces > before.in_godown:
        raise ValidationError(
            {
                "pieces": _("In the godown now: %(pieces)s. You cannot take out more.")
                % {"pieces": before.in_godown}
            }
        )
    return change, saved_now


def lock_items(business, keys):
    """These items by their keys, locked until the transaction ends. An item that is not this
    business's is not found.

    Every service that changes what holds pieces, or how many there are, locks its items here
    before it looks. They are locked in the order of their keys, so two saves never wait for
    each other (ADR-0021).
    """
    items = Item.objects.for_business(business).filter(pk__in=keys).order_by("pk")
    locked = {item.pk: item for item in items.select_for_update(no_key=True)}
    if len(locked) != len(set(keys)):
        raise Http404
    return locked


def _godown_of(business, branch):
    """The branch's only godown. Once a second one exists this fails out loud, and the page
    must ask which one (BUS-9)."""
    return Godown.objects.for_business(business).for_branch(branch).get()
