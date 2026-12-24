"""How a list finds its rows, and which names are nearly the same (docs/DESIGN.md, The screens).

Plain functions on the names a selector has read. No business rules.
"""

from difflib import get_close_matches
from itertools import groupby

from apps.core.phones import is_digits, is_in_phone, without_zero_in_brackets
from apps.core.text import tidy, words_of

#: Words that say nothing about a name.
SMALL_WORDS = {"and", "with", "the", "for"}


def asked_words(search):
    """The words of a search that can also find a phone number."""
    return words_of(without_zero_in_brackets(tidy(search)))


def is_found(words, names, phone=""):
    """Whether every typed word is in one of these names, in any order. Digits that stand together
    are one phone number, however it was typed, or a part of one."""
    names = "\n".join(names).casefold()
    return all(
        (digits and is_in_phone("".join(together), phone))
        or all(word in names for word in together)
        for digits, together in ((key, list(group)) for key, group in groupby(words, is_digits))
    )


def nearly_same(name, records):
    """The records whose name is nearly this one, the nearest first. Those just as near stay in the
    order they came in.

    A word counts when it is part of the record's name, or a slip away from a word of it. Two of the
    words must count, or the only one: half the stock is steel. Words of one or two letters, like
    the 6 and the ft of a size, say nothing alone.
    """
    words = [word for word in words_of(name) if len(word) > 2 and word not in SMALL_WORDS]
    if not words:
        return []

    def alike(record):
        theirs = words_of(record.name)
        return sum(
            word in record.name.casefold() or bool(get_close_matches(word, theirs, cutoff=0.8))
            for word in words
        )

    scores = [(alike(record), record) for record in records]
    enough = min(2, len(words))
    near = sorted((pair for pair in scores if pair[0] >= enough), key=lambda pair: -pair[0])
    return [record for _score, record in near]
