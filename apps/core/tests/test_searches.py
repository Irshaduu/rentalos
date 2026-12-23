"""The words of a search, marked in the names it found (apps/core/templatetags/searches.py)."""

import pytest

from apps.core.templatetags.searches import marked


@pytest.mark.parametrize(
    ("name", "search", "shown"),
    [
        ("Chafing dish, steel", "", "Chafing dish, steel"),
        ("Chafing dish, steel", "STEEL dish", "Chafing <mark>dish</mark>, <mark>steel</mark>"),
        # The search finds an item by its words with no comma or bracket at their ends.
        (
            "Chafing dish, steel",
            "chafing, (steel)",
            "<mark>Chafing</mark> dish, <mark>steel</mark>",
        ),
        # Two words that meet or overlap are one mark.
        ("Teapot", "tea eap", "<mark>Teap</mark>ot"),
        # A word of the category, not of the name.
        ("Chafing dish", "vessels", "Chafing dish"),
        # A name whose small letters are longer is left as it is.
        ("İ tray", "tray", "İ tray"),
    ],
)
def test_stock_20_the_typed_words_are_marked_in_a_name(name, search, shown):
    assert marked(name, search) == shown


def test_a_name_and_a_search_are_never_read_as_html():
    assert marked("<b>Tray</b> & lid", "b>tray lid") == (
        "&lt;<mark>b&gt;Tray</mark>&lt;/b&gt; &amp; <mark>lid</mark>"
    )
