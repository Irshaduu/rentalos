"""Phone numbers: one kept form, however they were typed (apps/core/phones.py)."""

import pytest
from django import forms
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db.models import CheckConstraint

from apps.core.phones import (
    PhoneField,
    PhoneFormField,
    in_kept_form,
    is_digits,
    is_in_phone,
    kept_phone,
    shown_phone,
)

KEPT = "+919000000001"


#: Every way to type that one number. The search of the customers finds each too (CUST-4).
SHAPES = [
    "9000000001",
    "90000 00001",
    " 90000-00001 ",
    "(90000) 00001",
    "90000.00001",
    "90000 - 00001",
    "90000 \u2013 00001",
    "090000 00001",
    "+91 90000 00001",
    "+91-90000-00001",
    "(+91) 90000 00001",
    "+91 (0) 90000 00001",
    "+91(0)9000000001",
    "+91-(0)90000-00001",
    "(+91) (0)90000 00001",
    "+91-0-90000-00001",
    "91 90000 00001",
    "0091 90000 00001",
    "0091 (0) 90000 00001",
    # A no-break space and a no-break hyphen, and the marks a phone puts around a number
    # copied from its contacts.
    "\u202a+91\u00a090000\u201100001\u202c",
    KEPT,
]


@pytest.mark.parametrize("typed", SHAPES)
def test_one_number_is_kept_in_one_form_however_it_was_typed(typed):
    assert kept_phone(typed) == KEPT


@pytest.mark.parametrize(
    ("typed", "kept", "shown"),
    [
        # Its own first digits are 91.
        ("91000 00001", "+919100000001", "91000 00001"),
        # A landline, with its area.
        ("0400 200 0001", "+914002000001", "04002000001"),
        # Another country.
        ("+1 202 555 0101", "+12025550101", "+12025550101"),
        ("001 202 555 0101", "+12025550101", "+12025550101"),
        # The 0 that is dialled only inside that country.
        ("+44 (0)20 0000 0001", "+442000000001", "+442000000001"),
        ("0044 (0) 20 0000 0001", "+442000000001", "+442000000001"),
        # A 0 with no brackets may belong to the number, as in Italy.
        ("+39 06 0000 0001", "+390600000001", "+390600000001"),
        ("", "", ""),
        # A person who writes a line for "none".
        (" - ", "", ""),
    ],
)
def test_a_number_shows_as_people_dial_it_and_comes_back_the_same(typed, kept, shown):
    assert kept_phone(typed) == kept
    assert shown_phone(kept) == shown
    assert kept_phone(shown) == kept


@pytest.mark.parametrize(
    "typed",
    [
        "90000",
        "90000 0000",
        "90000 000011",
        "00000 00001",
        "+91 90000 0001",
        "+0 90000 00001",
        "+1234567890123456",
        "9000000001, 9000000002",
        "9000000001/2",
        "ninety",
        "+",
        "9000000001+",
        # The digits of another script: Python reads them as digits, and a phone does not.
        "\u0d6f\u0d66\u0d66\u0d66\u0d66\u0d66\u0d66\u0d66\u0d66\u0d67",
    ],
)
def test_what_is_no_whole_number_is_refused(typed):
    with pytest.raises(ValidationError, match="Type one whole number"):
        kept_phone(typed)


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("9000000001", True),
        ("0001", True),
        ("+91 90000", True),
        ("0091 90000", True),
        ("090000", True),
        ("90000-00001", True),
        ("9000000002", False),
        ("0002", False),
        ("0", True),
    ],
)
def test_a_part_of_a_number_finds_it(typed, found):
    assert is_digits(typed)
    assert is_in_phone(typed, KEPT) is found


@pytest.mark.parametrize("word", ["events", "4th", "", "+", "-"])
def test_a_word_is_no_part_of_a_number(word):
    assert not is_digits(word)


def test_a_box_shows_a_saved_number_and_a_wrong_one_comes_back_as_it_was_typed():
    class Planted(forms.Form):
        phone = PhoneFormField()

    opened = Planted(initial={"phone": KEPT})
    refused = Planted({"phone": "90000"})

    assert 'value="90000 00001"' in str(opened["phone"])
    assert not refused.is_valid()
    assert 'value="90000"' in str(refused["phone"])


def test_every_phone_column_has_its_check():
    columns = [
        (model, field)
        for model in apps.get_models()
        for field in model._meta.concrete_fields
        if isinstance(field, PhoneField)
    ]
    missing = [
        f"{model._meta.label}.{field.name}"
        for model, field in columns
        if in_kept_form(field.name)
        not in [
            constraint.condition
            for constraint in model._meta.constraints
            if isinstance(constraint, CheckConstraint)
        ]
    ]

    assert columns
    assert missing == [], "Add models.CheckConstraint(condition=in_kept_form(...)) to its Meta."
