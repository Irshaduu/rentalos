"""The box for a count of pieces: a whole number, like 48. Every count is in pieces."""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.utils.translation import gettext_lazy as _

from apps.core.boxes import MustBeSent
from apps.core.forms import NUMBER_BOX, text_box

#: The most one box takes, 99,999, so a slip of a key never fills the stock.
MAX_DIGITS = 5

#: The digits 0 to 9 only. Python reads more than this as a whole number, like "1_000" and
#: the digits of other scripts, and Django's own box reads "4.0" too.
TYPED_PIECES = re.compile(r"[0-9]+")


class PiecesFormField(MustBeSent, forms.IntegerField):
    """The box for a count of pieces, as strict as the box for money (ADR-0028).

    A comma is refused, not removed, because a slip like "1,00" would become 100. The
    count is above 0. With allow_zero it takes 0 too, like the pieces that came back.
    """

    widget = text_box(**{"class": NUMBER_BOX, "inputmode": "numeric"})
    default_error_messages = {
        "required": _("Type how many pieces."),
        "invalid": _("Type the pieces as a whole number, like 48, with no commas."),
        "too_many": _("One box takes at most 99999 pieces."),
    }

    def __init__(self, *, allow_zero=False, **kwargs):
        super().__init__(**kwargs)
        if not allow_zero:
            self.validators.append(MinValueValidator(1, _("Type at least 1 piece.")))

    def to_python(self, value):
        if not isinstance(value, str):
            return super().to_python(value)
        typed = value.strip()
        if not typed:
            return None
        if not TYPED_PIECES.fullmatch(typed):
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        digits = typed.lstrip("0") or "0"
        # Before Python reads it: a very long line of digits is refused at once.
        if len(digits) > MAX_DIGITS:
            raise ValidationError(self.error_messages["too_many"], code="too_many")
        return int(digits)
