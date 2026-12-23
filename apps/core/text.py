"""What a person typed: tidied before it is saved, compared, and searched for."""

import string
import unicodedata

from django.db.models import F, Func, Value
from django.db.models.functions import Lower, Trim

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


def one_spelling(column):
    """A name as PostgreSQL compares it: small letters, and one space between its words. So a
    unique constraint on it refuses the same name in other letters."""
    one_space = Func(F(column), Value(r"\s+"), Value(" "), Value("g"), function="REGEXP_REPLACE")
    return Lower(Trim(one_space))


def words_of(typed):
    """The words of a search or a name, in small letters, with no comma or bracket at their
    ends. A list marks the same words that found its row."""
    words = (word.strip(string.punctuation) for word in tidy(typed).casefold().split())
    return [word for word in words if word]
