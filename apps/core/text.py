"""Tidying what a person typed, for every app that keeps a name."""

import unicodedata

#: The two joiners that Malayalam and other Indian scripts put between letters. Nobody
#: sees them, and the letters need them.
JOINERS = "\u200c\u200d"


def tidy(typed):
    """What a person typed or pasted, ready to save.

    Spaces at the ends and double spaces go, so a second copy cannot hide behind them.
    So does what nobody can see, like the marks a chat app puts around copied text. A
    letter that can be stored in one character or in two is kept in one (Unicode's NFC),
    so two names that look the same are the same.
    """
    seen = "".join(
        letter for letter in typed if letter.isprintable() or letter.isspace() or letter in JOINERS
    )
    return unicodedata.normalize("NFC", " ".join(seen.split()))
