"""The items the business rents out, and every change to their counts and prices.

The rules: docs/rules/stock.md. What is available is never stored: it is worked out from
these rows and from what holds pieces (holds.py, availability.py, ADR-0021).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, BusinessModel, Godown, WrittenOnce
from apps.core.money import MoneyField
from apps.core.text import one_spelling

NAME_TAKEN = _("The stock already has an item with this name.")


class Category(BusinessModel):
    """A group of items. Four today, made with the business (STOCK-4)."""

    name = models.CharField(_("name"), max_length=50)
    # The name of an icon in the sprite. It stands for an item with no photo.
    sign = models.CharField(_("sign"), max_length=50)
    # Its place in the order of every list and of the Loading Sheet.
    place = models.PositiveSmallIntegerField(_("place in the order"))

    class Meta(BusinessModel.Meta):
        verbose_name = _("category")
        verbose_name_plural = _("categories")
        constraints = [
            *BusinessModel.Meta.constraints,
            models.UniqueConstraint(
                one_spelling("name"),
                "business",
                name="stock_category_name_once",
                violation_error_message=_("This business already has a category with this name."),
            ),
            models.UniqueConstraint(fields=["business", "place"], name="stock_category_place_once"),
        ]

    def __str__(self):
        return self.name


class Item(BusinessModel):
    """One type of thing the business rents out (STOCK-1). Never deleted (STOCK-5).

    How many pieces it has is no column: it is the sum of its count changes (STOCK-6).
    """

    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="+", verbose_name=_("category")
    )
    name = models.CharField(_("name"), max_length=100)
    rent = MoneyField(_("rent"))
    # Empty means not known yet. It is never read as 0 (STOCK-16, BILL-9).
    purchase_price = MoneyField(_("purchase price"), null=True, blank=True)

    # The rule compares one spelling of the name, not the column itself.
    said_beside = ((NAME_TAKEN, "name"),)

    class Meta(BusinessModel.Meta):
        verbose_name = _("item")
        verbose_name_plural = _("items")
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("category", name="stock_item_category_same_business"),
            models.UniqueConstraint(
                one_spelling("name"),
                "business",
                name="stock_item_name_once",
                violation_error_message=NAME_TAKEN,
            ),
            models.CheckConstraint(condition=Q(rent__gt=0), name="stock_item_rent_above_zero"),
            models.CheckConstraint(
                condition=Q(purchase_price__gt=0), name="stock_item_purchase_price_above_zero"
            ),
        ]

    def __str__(self):
        return self.name


class ItemPhoto(BusinessModel):
    """An item's one photo, in the two sizes the server made (STOCK-17, ADR-0022).

    Each new photo is a new row, so its key is a new address, and a phone may keep what an address
    showed (STOCK-18). It takes the place of the old one, which nobody needs any more: a photo says
    nothing about a booking or money (STOCK-23).

    Its bytes are read only to show them. A list asks for the key alone (selectors.py).
    """

    item = models.OneToOneField(
        Item, on_delete=models.PROTECT, related_name="photo", verbose_name=_("item")
    )
    # JPEGs. The small one is a square for the lists; the big one is for the item's box.
    small = models.BinaryField(_("small photo"))
    big = models.BinaryField(_("big photo"))

    can_be_deleted = True

    class Meta(BusinessModel.Meta):
        verbose_name = _("item photo")
        verbose_name_plural = _("item photos")
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("item", name="stock_itemphoto_item_same_business"),
        ]

    def __str__(self):
        return str(self.item)


class Why(models.TextChoices):
    """Why a count changed (STOCK-7). Each reason goes one way: in or out."""

    BOUGHT = "bought", _("Bought new")
    FOUND = "found", _("Found in a count")
    BROKEN = "broken", _("Broken or worn out")
    LOST = "lost", _("Lost")
    FEWER = "fewer", _("Counted fewer")
    # The system's own. Nobody picks these.
    FIRST = "first", _("First count")
    CHARGED = "charged", _("Charged on a final bill")
    BILL_CANCELLED = "bill_cancelled", _("Final bill cancelled")
    CAME_BACK = "came_back", _("Came back after its bill")


#: The reasons a person picks from, for pieces in and for pieces out.
PICKED_IN = (Why.BOUGHT, Why.FOUND)
PICKED_OUT = (Why.BROKEN, Why.LOST, Why.FEWER)

#: Every reason, by its way.
WHY_IN = (*PICKED_IN, Why.FIRST, Why.BILL_CANCELLED, Why.CAME_BACK)
WHY_OUT = (*PICKED_OUT, Why.CHARGED)


class CountChange(WrittenOnce, BranchModel):
    """One change to the pieces of an item in a godown (STOCK-7). A wrong one is put right by
    the opposite one (STOCK-8)."""

    item = models.ForeignKey(
        Item, on_delete=models.PROTECT, related_name="+", verbose_name=_("item")
    )
    godown = models.ForeignKey(
        Godown, on_delete=models.PROTECT, related_name="+", verbose_name=_("godown")
    )
    # Above 0 for pieces in, below 0 for pieces out. So the pieces owned are a plain sum.
    pieces = models.IntegerField(_("pieces"))
    why = models.CharField(_("why"), max_length=20, choices=Why)
    note = models.CharField(_("note"), max_length=200, blank=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BranchModel.Meta):
        verbose_name = _("count change")
        verbose_name_plural = _("count changes")
        constraints = [
            *BranchModel.Meta.constraints,
            SameBusiness("item", name="stock_countchange_item_same_business"),
            SameBusiness("godown", name="stock_countchange_godown_same_business"),
            SameBranch("godown", name="stock_countchange_godown_same_branch"),
            # Refuses 0 and an unknown reason too.
            models.CheckConstraint(
                condition=Q(why__in=WHY_IN, pieces__gt=0) | Q(why__in=WHY_OUT, pieces__lt=0),
                name="stock_countchange_goes_its_way",
                violation_error_message=_("These pieces do not go the way of their reason."),
            ),
        ]

    def __str__(self):
        return f"{self.pieces:+d}, {self.get_why_display()}"


class Price(models.TextChoices):
    """The two prices of an item. Each value is the name of its column on Item."""

    RENT = "rent", _("Rent")
    PURCHASE_PRICE = "purchase_price", _("Purchase price")


class PriceChange(WrittenOnce, BusinessModel):
    """One change of an item's rent or purchase price (STOCK-14). An empty purchase price was,
    or is, not known."""

    item = models.ForeignKey(
        Item, on_delete=models.PROTECT, related_name="+", verbose_name=_("item")
    )
    price = models.CharField(_("which price"), max_length=20, choices=Price)
    old_amount = MoneyField(_("what it was"), null=True, blank=True)
    new_amount = MoneyField(_("what it is"), null=True, blank=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BusinessModel.Meta):
        verbose_name = _("price change")
        verbose_name_plural = _("price changes")
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("item", name="stock_pricechange_item_same_business"),
            models.CheckConstraint(
                condition=Q(old_amount__gt=0), name="stock_pricechange_old_above_zero"
            ),
            models.CheckConstraint(
                condition=Q(new_amount__gt=0), name="stock_pricechange_new_above_zero"
            ),
            # Only a purchase price may be empty, and never on both sides.
            models.CheckConstraint(
                condition=Q(price=Price.RENT, old_amount__isnull=False, new_amount__isnull=False)
                | (
                    Q(price=Price.PURCHASE_PRICE)
                    & (Q(old_amount__isnull=False) | Q(new_amount__isnull=False))
                ),
                name="stock_pricechange_has_its_amounts",
            ),
        ]

    def __str__(self):
        return f"{self.get_price_display()}: {self.old_amount}, {self.new_amount}"


class NameChange(WrittenOnce, BusinessModel):
    """One change of an item's name (STOCK-24)."""

    item = models.ForeignKey(
        Item, on_delete=models.PROTECT, related_name="+", verbose_name=_("item")
    )
    old_name = models.CharField(_("what it was"), max_length=100)
    new_name = models.CharField(_("what it is"), max_length=100)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=_("made by"),
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BusinessModel.Meta):
        verbose_name = _("name change")
        verbose_name_plural = _("name changes")
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("item", name="stock_namechange_item_same_business"),
        ]

    def __str__(self):
        return f"{self.old_name}, {self.new_name}"
