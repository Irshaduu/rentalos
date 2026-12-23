"""Tidying what a person typed (apps/core/text.py)."""

import pytest

from apps.core.text import tidy


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("  Anjali   K ", "Anjali K"),
        ("Anjali\tK\n", "Anjali K"),
        # A no-break space, and the marks a chat app puts around copied text.
        ("Anjali\u00a0K", "Anjali K"),
        ("\u200eAnjali\u200b\u202c", "Anjali"),
        ("", ""),
        (" \u200b ", ""),
        # An accent typed as a letter of its own becomes one letter.
        ("Jose\u0301", "Jos\u00e9"),
        # A Malayalam name keeps its joiner: the letters need it.
        ("\u0d28\u0d4d\u200d", "\u0d28\u0d4d\u200d"),
    ],
)
def test_a_typed_name_is_tidied_and_keeps_its_letters(typed, kept):
    assert tidy(typed) == kept
