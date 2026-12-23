"""Phone numbers: one form in the database, however they were typed (docs/ARCHITECTURE.md, Shared
rules). So a search, a second customer with the same number, a call and a WhatsApp link all work.

The kept form is a plus, the country's code and the number, with nothing between them, like
+919000000001. A number typed with no country code is Indian.
"""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.forms import text_box
from apps.core.text import tidy

#: The kept form. A number has at most 15 digits with its country's code (ITU-T E.164).
KEPT = r"^\+[1-9][0-9]{6,14}$"
MAX_LENGTH = 16

#: What people and phones put between the digits: spaces, dots, brackets, and every kind of
#: hyphen. A comma or a slash stands between two numbers, so it is refused.
BETWEEN = re.compile(r"[\s().\u2010-\u2015-]+")

#: The 0 that people write in brackets after a country's code, as in +44 (0)20 0000 0001. It is
#: dialled only inside that country, so it is no part of the number.
ZERO_IN_BRACKETS = re.compile(r"((?:\+|\b00)\s?[1-9][0-9]{0,2}[\s().\u2010-\u2015-]*)\(0\)")

TYPE_A_NUMBER = _(
    "Type one whole number, like 90000 00001. A number of another country starts with + and its "
    "code."
)


def without_zero_in_brackets(typed):
    """What was typed, with no (0) after a country's code. A search uses it on all its words,
    before they are cut apart."""
    return ZERO_IN_BRACKETS.sub(r"\1", typed)


def kept_phone(typed):
    """A typed number in its kept form, or "" for none. What is no whole number is refused.

    An Indian number has 10 digits, and may come with a 0 or a 91 before them.
    """
    bare = BETWEEN.sub("", without_zero_in_brackets(tidy(typed)))
    if not bare:
        return ""
    if bare.startswith(("+", "00")):
        digits = bare.removeprefix("+" if bare.startswith("+") else "00")
    else:
        digits = bare.removeprefix("0")
        if not (len(digits) == 12 and digits.startswith("91")):
            digits = f"91{digits}"
    if digits.startswith("91"):
        # Written as +91 0 90000 00001 too.
        national = digits.removeprefix("91").removeprefix("0")
        digits = f"91{national}" if re.fullmatch(r"[1-9][0-9]{9}", national) else ""
    if not re.fullmatch(KEPT, f"+{digits}"):
        raise ValidationError(TYPE_A_NUMBER, code="invalid")
    return f"+{digits}"


def shown_phone(kept):
    """A kept number as people read and dial it here: 90000 00001 (docs/DESIGN.md, Numbers and
    dates). An Indian number that no mobile has gets its 0, and another country's its code."""
    if mobile := re.fullmatch(r"\+91([6-9][0-9]{4})([0-9]{5})", kept):
        return " ".join(mobile.groups())
    return f"0{kept.removeprefix('+91')}" if kept.startswith("+91") else kept


def is_in_phone(typed, kept):
    """Whether these typed digits are a part of a kept number, or its start as people write it:
    0483 finds +91483. Only for what is_digits() says are digits. The + may be gone: a search
    drops the signs around its words."""
    typed = BETWEEN.sub("", typed).removeprefix("+")
    if typed in kept:
        return True
    start = typed.lstrip("0")
    if not start:
        return False
    if kept.startswith((f"+{start}", f"+91{start}")):
        return True
    # A whole number with a 0 after its country's code, as the box for a phone takes it.
    try:
        return kept_phone(f"+{start}") == kept
    except ValidationError:
        return False


def is_digits(word):
    """Whether a word of a search can only be a part of a phone number."""
    return re.fullmatch(r"\+?[0-9]+", BETWEEN.sub("", word)) is not None


def in_kept_form(column):
    """The check that every phone column has in its Meta: empty, or in the kept form."""
    return models.Q(**{column: ""}) | models.Q(**{f"{column}__regex": KEPT})


class PhoneField(models.CharField):
    """A column with one phone number in its kept form. full_clean() puts it there, so a service
    may give it as it was typed. Its model's Meta has the check: in_kept_form()."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", MAX_LENGTH)
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        return kept_phone(super().to_python(value) or "")


class PhoneFormField(forms.CharField):
    """The box for a phone number. It gives the kept form, and shows a saved one as people read
    it."""

    widget = text_box(inputmode="tel")

    def to_python(self, value):
        return kept_phone(super().to_python(value))

    def prepare_value(self, value):
        return shown_phone(value) if re.fullmatch(KEPT, value or "") else value
