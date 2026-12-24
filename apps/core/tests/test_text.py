"""Tidying what a person typed (apps/core/text.py)."""

import pytest

from apps.core.text import FILE_NAME_LENGTH, named_file, tidy, tidy_lines, words_of

#: The Malayalam word for plate. Like many names it ends in the joining sign, the chandrakkala.
PLATE = "\u0d2a\u0d4d\u0d32\u0d47\u0d31\u0d4d\u0d31\u0d4d"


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
        # A Malayalam name keeps its joiner where the letters need it.
        ("\u0d28\u0d4d\u200d\u0d31", "\u0d28\u0d4d\u200d\u0d31"),
        ("\u0d15\u0d4d\u200c\u0d37", "\u0d15\u0d4d\u200c\u0d37"),
        ("\u0d15\u0d4d\u200d\u0d37", "\u0d7f\u0d37"),
        ("\u0d2e\u0d4d\u200d", "\u0d2e\u0d4d\u200d"),
        # A chillu letter as older text writes it is the one letter that phones write now.
        ("\u0d28\u0d4d\u200d", "\u0d7b"),
        ("\u0d2a\u0d3e\u0d32\u0d4d\u200d", "\u0d2a\u0d3e\u0d7d"),
        (
            "\u0d2a\u0d3e\u0d32\u0d4d\u200d\u0d15\u0d4d\u0d15\u0d2a\u0d4d",
            "\u0d2a\u0d3e\u0d7d\u0d15\u0d4d\u0d15\u0d2a\u0d4d",
        ),
        # Hindi writes a half letter with one, also at the end.
        ("\u0915\u094d\u200d", "\u0915\u094d\u200d"),
        # Bengali writes one before its joining sign too.
        ("\u09b0\u200d\u09cd\u09af", "\u09b0\u200d\u09cd\u09af"),
        # A joiner that changes nothing goes: two in a row, at the end, or beside a plain letter.
        ("\u0d28\u0d4d\u200d\u200d", "\u0d7b"),
        ("\u0d15\u0d4d\u200c\u200c\u0d37", "\u0d15\u0d4d\u200c\u0d37"),
        ("\u0d2a\u0d4d\u200d\u200d\u0d32", "\u0d2a\u0d4d\u200d\u0d32"),
        ("\u0d15\u0d4d\u200c", "\u0d15\u0d4d"),
        # At the end of a Malayalam word, after a letter with no chillu form, and before its sign.
        (f"{PLATE}\u200d", PLATE),
        (f"{PLATE}\u200d, {PLATE}\u200d", f"{PLATE}, {PLATE}"),
        (f"{PLATE[:-1]}\u200d{PLATE[-1]}", PLATE),
        ("\u0d28\u200d\u0d28", "\u0d28\u0d28"),
    ],
)
def test_a_typed_name_is_tidied_and_keeps_its_letters(typed, kept):
    assert tidy(typed) == kept
    assert tidy(kept) == kept


#: What nobody sees: the joiners, the marks that choose a look, and blank letters.
UNSEEN = [
    "\u200c",
    "\u200d",
    "\u034f",
    "\ufe0f",
    "\u115f",
    "\u1160",
    "\u3164",
    "\uffa0",
    "\u2800",
    "\u17b4",
    "\u180b",
    "\U000e0100",
]


@pytest.mark.parametrize("unseen", UNSEEN, ids=lambda letter: f"U+{ord(letter):04X}")
def test_what_nobody_can_see_goes_from_a_name(unseen):
    for typed in (f"Steel tray{unseen}", f"Steel{unseen} tray", f"{unseen}Ste{unseen * 2}el tray"):
        assert tidy(typed) == "Steel tray"
    # A name of nothing else is empty, so its box refuses it.
    assert tidy(unseen) == tidy(f"{unseen} {unseen}") == ""


def test_a_box_of_several_lines_keeps_its_lines_and_loses_the_empty_ones():
    assert tidy_lines(" 12  Market Road\r\n \r\nSample Town \n") == "12 Market Road\nSample Town"
    assert tidy_lines(" \n ") == ""


def test_a_search_is_read_as_its_words():
    assert words_of(" Chafing  DISH, (steel) - ") == ["chafing", "dish", "steel"]
    assert words_of("Pearl \u2013 Events\u2014") == ["pearl", "events"]


@pytest.mark.parametrize(
    ("whose", "name"),
    [
        (["Example Events"], "Example Events Estimate 0042"),
        # What a phone or a laptop may refuse in a name goes.
        (['A/B: "Events" (Town)?'], "A-B Events Town Estimate 0042"),
        (["Jos\u00e9 \u2013 Events"], "Jose - Events Estimate 0042"),
        (["  Two   spaces\n"], "Two spaces Estimate 0042"),
        # A missing word is left out, and so is one with no plain letter.
        (["", "Events"], "Events Estimate 0042"),
        ([PLATE], "Estimate 0042"),
    ],
)
def test_paper_7_a_file_is_named_in_plain_letters(whose, name):
    assert named_file(whose, "Estimate 0042") == name


def test_paper_7_a_long_name_is_cut_and_never_the_number():
    name = named_file(["A" * 200], "Final bill 26-27/0045")

    assert len(name) == FILE_NAME_LENGTH
    assert name.endswith("A Final bill 26-27-0045")
