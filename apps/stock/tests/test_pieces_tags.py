"""How the pages show pieces and names (apps/stock/templatetags/pieces.py)."""

import pytest

from apps.stock.availability import Standing
from apps.stock.models import CountChange, Why
from apps.stock.templatetags.pieces import bar_parts, marked, with_its_way


def percent(text):
    return float(text.removesuffix("%"))


@pytest.mark.parametrize(
    "pieces",
    [
        {"owned": 160, "booked": 90, "out": 68, "gone": 1},
        {"owned": 5000, "booked": 1, "out": 1, "gone": 1},
        # More held than owned: nothing is available, and the bar is still only full.
        {"owned": 10, "booked": 15, "out": 0, "gone": 0},
    ],
)
def test_avail_9_the_bar_is_full_and_no_part_of_it_is_too_thin_to_see(pieces):
    parts = bar_parts(Standing(**pieces, held_by=()))

    starts = [percent(part["x"]) for part in parts]
    widths = [percent(part["width"]) for part in parts]
    assert starts[0] == 0
    assert starts[-1] + widths[-1] == pytest.approx(100, abs=0.02)
    assert min(widths) > 1
    # Each part ends before the next one starts.
    assert all(a + b < c for a, b, c in zip(starts, widths, starts[1:], strict=False))


def test_an_item_with_no_pieces_has_an_empty_bar():
    assert bar_parts(Standing(owned=0, booked=0, out=0, gone=0, held_by=())) == []


@pytest.mark.parametrize(
    ("pieces", "why", "shown"),
    [
        (1200, Why.BOUGHT, "+1,200"),
        (-3, Why.LOST, "\N{MINUS SIGN}3"),
        (48, Why.FIRST, "48"),
    ],
)
def test_a_change_shows_its_way(pieces, why, shown):
    assert with_its_way(CountChange(pieces=pieces, why=why)) == shown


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
