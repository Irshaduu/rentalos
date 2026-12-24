"""Changes to the stock: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/stock.md.
"""

import io
from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image, ImageOps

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
    ItemPhoto,
    NameChange,
    Price,
    PriceChange,
    Why,
)
from apps.stock.selectors import look_at_count, more_than_owned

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

#: The two sizes of a photo, in pixels: the square of the lists, and the longest side of the big
#: one (ADR-0022).
SMALL_PHOTO = 192
BIG_PHOTO = 1200
PHOTO_QUALITY = 80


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
    """Two people can type one name at the same moment. The model's check before saving then
    finds nothing, and PostgreSQL refuses the second."""
    try:
        yield
    except IntegrityError as error:
        if error.__cause__.diag.constraint_name != "stock_item_name_once":
            raise
        raise ValidationError({"name": NAME_TAKEN}) from None


@_name_refused_beside_its_box()
@transaction.atomic
def add_item(
    business,
    branch,
    key,
    by,
    *,
    name,
    category,
    rent,
    pieces,
    purchase_price=None,
    photo=None,
    now=None,
):
    """Adds an item with its first count and its photo, under the key its form was opened with
    (STOCK-1). `photo` is a picture as read_picture() gives it (apps/core/pictures.py).

    Answers with the item and whether this call saved it: the same form sent twice adds one
    item, and counts its pieces once. With no pieces yet, there is no count to write.
    """
    item, saved_now = save_once(
        Item(
            id=key,
            business=business,
            name=tidy(name),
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
            made_at=now or timezone.now(),
        )
        first.full_clean()
        first.save()
    if saved_now and photo:
        _photo_of(business, item.pk, photo).save()
    return item, saved_now


@_name_refused_beside_its_box()
@transaction.atomic
def edit_item(business, key, by, *, changes):
    """Changes an item: its name, category, rent or purchase price.

    `changes` holds only the boxes this person changed, so two people never undo each other's
    work. A form holds only the boxes its role may change (ROLE-9). A new rent or purchase
    price keeps what it was, who and when (STOCK-14), and touches no saved line (STOCK-13). So
    does a new name (STOCK-24).
    """
    if unknown := changes.keys() - EDITABLE:
        raise ValueError(f"An item's {', '.join(sorted(unknown))} cannot be changed here.")
    item = lock_items(business, [key])[key]
    old = {column: getattr(item, column) for column in ["name", *Price.values]}
    for column, value in changes.items():
        setattr(item, column, tidy(value) if column == "name" else value)
    item.full_clean()
    item.save(update_fields=list(changes))

    now = timezone.now()
    if item.name != old["name"]:
        NameChange(
            business=business,
            item=item,
            old_name=old["name"],
            new_name=item.name,
            made_by=by,
            made_at=now,
        ).save()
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
def set_photo(business, key, photo):
    """Gives an item its photo. A new one takes the place of the old (STOCK-23), so the same photo
    sent twice leaves one. `photo` is a picture, as for add_item()."""
    new = _photo_of(business, key, photo)
    # Two photos of one item meet here, so the second finds the first and replaces it.
    lock_items(business, [key])
    ItemPhoto.objects.for_business(business).filter(item=key).delete()
    new.save()


def _photo_of(business, key, photo):
    small, big = photo_sizes(photo)
    return ItemPhoto(business=business, item_id=key, small=small, big=big)


def photo_sizes(photo):
    """The small and the big photo made from a picture, as JPEGs. Nothing else of its file is in
    them, like where it was taken (STOCK-17)."""
    if photo.mode == "RGBA":
        # A JPEG has no clear parts. They turn white, not black.
        white = Image.new("RGB", photo.size, "white")
        white.paste(photo, mask=photo)
        photo = white
    small = ImageOps.fit(photo, (SMALL_PHOTO, SMALL_PHOTO), Image.Resampling.LANCZOS)
    big = photo.copy()
    # Never bigger than it was.
    big.thumbnail((BIG_PHOTO, BIG_PHOTO), Image.Resampling.LANCZOS)
    return _jpeg_of(small), _jpeg_of(big)


def _jpeg_of(picture):
    # Pillow carries the details of the file along, and would write some of them again.
    picture.info = {}
    file = io.BytesIO()
    picture.save(file, "JPEG", quality=PHOTO_QUALITY, optimize=True)
    return file.getvalue()


class LeavesShort(Exception):
    """Taking these pieces out leaves a booking short, and the person has not seen it yet
    (STOCK-10). Nothing was saved. `look` is what the change would do."""

    def __init__(self, look):
        super().__init__(f"{look.short.pieces} pieces short on {look.short.date}")
        self.look = look


@transaction.atomic
def change_count(business, branch, key, by, *, item, pieces, why, note="", warned=False, now=None):
    """Adds pieces to an item, or takes them out, for a reason a person picks (STOCK-7).

    `pieces` is how many, above 0; the reason says which way. Answers with the count change
    and whether this call saved it: the same form sent twice counts once. Only pieces that are
    in the godown now can be taken out (STOCK-9).

    A booking left short does not stop it, once the person was `warned` about it for these
    pieces. Until then it raises LeavesShort: another save can change the answer after the page
    asked for it, so it is worked out again here, under the lock (STOCK-10).
    """
    if why not in PICKED_IN + PICKED_OUT:
        raise ValueError(f"{why!r} is not a reason a person picks.")
    # Two changes meet here, so the second sees the count of the first (STOCK-12).
    lock_items(business, [item.pk])
    now = now or timezone.now()
    taking = why in PICKED_OUT
    look = look_at_count(business, branch, item, pieces=pieces, taking=taking, now=now)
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
    if saved_now and look.too_many:
        in_godown = floatformat(look.standing.in_godown, "0g")
        raise ValidationError(
            {
                "pieces": _("In the godown now: %(pieces)s. You cannot take out more.")
                % {"pieces": in_godown}
            }
        )
    if saved_now and look.short and not warned:
        raise LeavesShort(look)
    return change, saved_now


@transaction.atomic
def count_by_itself(business, branch, moves, why, by, *, note, now):
    """Writes the system's own count changes (STOCK-7): a final bill charges pieces, its cancel puts
    them back, and a charged piece is found. `moves` is how many pieces of each item come in, or
    below 0 how many go out. The caller has locked the items (lock_items()), and has refused already
    whatever a person must hear about.
    """
    if why in PICKED_IN + PICKED_OUT:
        raise ValueError(f"A person picks {why!r}: use change_count().")
    if short := more_than_owned(business, branch, {item: -n for item, n in moves.items()}):
        raise ValueError(f"A count never goes below 0 (STOCK-6): {short}")
    godown = _godown_of(business, branch)
    for item, pieces in moves.items():
        change = CountChange(
            business=business,
            branch=branch,
            godown=godown,
            item=item,
            pieces=pieces,
            why=why,
            note=note,
            made_by=by,
            made_at=now,
        )
        change.full_clean()
        change.save()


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
