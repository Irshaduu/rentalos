"""What a search finds, which names are nearly the same (apps/core/searches.py), and the words of a
search marked in the names it found (apps/core/templatetags/searches.py)."""

from types import SimpleNamespace

import pytest

from apps.core.searches import asked_words, is_found, nearly_same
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


@pytest.mark.parametrize(
    ("search", "found"),
    [
        ("", True),
        ("pearl", True),
        ("town PEARL,", True),
        ("pearl other", False),
        ("1042", True),
        ("1043", False),
        # A phone number is found however it is typed, also beside a word.
        ("90000 00001 pearl", True),
        ("+91 (0) 90000-00001", True),
        ("90000 00002", False),
    ],
)
def test_every_typed_word_must_be_somewhere_in_the_row(search, found):
    row = ["Pearl Events", "Sample Town", "1042"]

    assert is_found(asked_words(search), row, "+919000000001") is found


def test_a_row_with_no_phone_number_is_searched_by_its_names():
    assert is_found(asked_words("1042"), ["1042"])
    assert not is_found(asked_words("90000"), ["1042"])


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("Perl Event", ["Pearl Events", "Pearl Weddings and Events"]),
        ("Lotus", ["Lotus"]),
        # One word that half of them have says nothing alone.
        ("Royal Events", []),
        ("KP", []),
        ("", []),
    ],
)
def test_names_that_are_nearly_the_same_stand_the_nearest_first(name, found):
    names = ["Lotus", "Pearl Events", "Pearl Weddings and Events", "Sample Events"]
    records = [SimpleNamespace(name=one) for one in names]

    assert [record.name for record in nearly_same(name, records)] == found
