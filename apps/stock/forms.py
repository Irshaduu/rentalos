"""Checks what was typed on the pages of stock.

Each form holds only the boxes its role may change (ROLE-9): the view asks the permissions and
says which ones.
"""

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.forms import ChangeForm, text_box
from apps.core.money import MoneyFormField
from apps.core.pictures import PictureFormField
from apps.core.pieces import PiecesFormField
from apps.stock.models import PICKED_IN, PICKED_OUT, Category, CountChange, Item


class ItemForm(forms.Form):
    """The boxes of an item that the two forms below share."""

    name = forms.CharField(
        label=_("Name"),
        max_length=Item._meta.get_field("name").max_length,
        widget=text_box(),
        error_messages={
            "required": _("Type the item's name."),
            "max_length": _(
                "Make the name shorter: at most %(limit_value)d letters. It has %(show_value)d."
            ),
        },
    )
    category = forms.ModelChoiceField(
        label=_("Category"),
        queryset=Category.objects.none(),
        widget=forms.RadioSelect,
        empty_label=None,
        error_messages={
            "required": _("Pick a category."),
            "invalid_choice": _("Pick a category."),
        },
    )
    rent = MoneyFormField(label=_("Rent for one piece, in rupees"))
    purchase_price = MoneyFormField(
        label=_("Purchase price of one piece, in rupees"),
        required=False,
        help_text=_(
            "Also the charge for a broken or missing piece. Only the Owner and the Accountant "
            "see it."
        ),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        categories = Category.objects.for_business(business).order_by("place")
        self.fields["category"].queryset = categories


class PhotoFormField(PictureFormField):
    """The box for an item's photo. static/js/photo.js makes the photo smaller (STOCK-17)."""

    def __init__(self, **kwargs):
        super().__init__(label=_("Photo"), **kwargs)
        self.widget.attrs["data-photo"] = True


class PhotoForm(forms.Form):
    """The photo of a saved item (ROLE-14)."""

    photo = PhotoFormField(error_messages={"required": _("Choose a photo.")})


class NewItemForm(ItemForm):
    """A new item, with its first count (ROLE-13) and its photo."""

    photo = PhotoFormField(required=False)
    pieces = PiecesFormField(label=_("Pieces you own"), allow_zero=True)

    field_order = ["photo", "name", "category", "pieces", "rent", "purchase_price"]

    def __init__(self, *args, with_purchase_price, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].help_text = _(
            'The name your team uses, like "Chafing dish, steel, 8 litre".'
        )
        if not with_purchase_price:
            del self.fields["purchase_price"]

    def photo_is_lost(self):
        """Whether a good photo came with a refused form. No browser lets a page fill a file box, so
        the photo has to be chosen again. photo.js does that by itself."""
        return bool(self.errors and self.cleaned_data.get("photo"))


class EditItemForm(ChangeForm, ItemForm):
    """A saved item, with only the boxes named in `boxes`."""

    def __init__(self, *args, item, boxes, **kwargs):
        opened_with = {name: getattr(item, name) for name in boxes}
        super().__init__(*args, business=item.business, initial=opened_with, **kwargs)
        for name in self.fields.keys() - boxes:
            del self.fields[name]
        if "name" in boxes:
            self.fields["name"].help_text = _("The name your team uses.")
        if "rent" in boxes:
            self.fields["rent"].help_text = _(
                "A new rent is for new estimates. Saved estimates and bookings keep the rent they "
                "were made with."
            )


class CountForm(forms.Form):
    """Pieces in or out, with why (STOCK-7). The page shows only the reasons of the picked way
    (stock.css), so each way has a list of its own, with its usual reason picked."""

    IN, OUT = "in", "out"

    way = forms.ChoiceField(
        label=_("Add or take out"),
        choices=[(IN, _("Add pieces")), (OUT, _("Take out pieces"))],
        initial=IN,
        widget=forms.RadioSelect,
        error_messages={"required": _("Pick one: add pieces, or take them out.")},
    )
    why_in = forms.ChoiceField(
        label=_("Why"),
        choices=[(why.value, why.label) for why in PICKED_IN],
        initial=PICKED_IN[0].value,
        required=False,
        widget=forms.RadioSelect,
    )
    why_out = forms.ChoiceField(
        label=_("Why"),
        choices=[(why.value, why.label) for why in PICKED_OUT],
        initial=PICKED_OUT[0].value,
        required=False,
        widget=forms.RadioSelect,
    )
    pieces = PiecesFormField(
        label=_("How many pieces"),
        error_messages={"required": _("Type how many pieces, like 20.")},
    )
    note = forms.CharField(
        label=_("Note, if you want"),
        max_length=CountChange._meta.get_field("note").max_length,
        required=False,
        widget=text_box(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["pieces"].widget.attrs["placeholder"] = "0"

    def clean(self):
        """Keeps the reason of the picked way. The other list is hidden, so it is never refused:
        nobody would see why."""
        typed = super().clean()
        way = typed.get("way")
        if way is None:
            return typed
        other = {self.IN: "why_out", self.OUT: "why_in"}[way]
        self.errors.pop(other, None)
        typed["why"] = typed.get(f"why_{way}")
        if not typed["why"] and f"why_{way}" not in self.errors:
            self.add_error(f"why_{way}", _("Pick why."))
        return typed
