"""What a person typed: tidied before it is saved, compared, and searched for."""

import re
import string
import unicodedata

from django.db.models import F, Func, Value
from django.db.models.functions import Lower, Trim

#: The two joiners that Malayalam and other Indian scripts put between letters. Nobody
#: sees them, and the letters need them.
JOINERS = "\u200c\u200d"

#: The letters and signs of the Indian scripts, and the sign in each one that joins two letters,
#: like the chandrakkala of Malayalam. A joiner says something only beside that sign.
INDIAN = "[\u0900-\u0dff]"
JOINING_SIGN = "[\u094d\u09cd\u0a4d\u0acd\u0b4d\u0bcd\u0c4d\u0ccd\u0d4d\u0dca]"

#: The Malayalam letters that have a chillu form: with the chandrakkala and U+200D after them they
#: look different, also at the end of a word.
WITH_A_CHILLU = "[\u0d15\u0d23\u0d28\u0d2e\u0d2f\u0d30\u0d32\u0d33\u0d34]"

#: A joiner where it changes nothing a person sees: beside English letters, or at the end of a
#: word. Only U+200D may end one, and in Malayalam only after a letter with a chillu form. It may
#: stand before a joining sign too, as in Bengali, but not in Malayalam. Of two in a row the first
#: one stays.
IDLE_JOINER = re.compile(
    f"(?<!{JOINING_SIGN})\u200d(?!(?!\u0d4d){JOINING_SIGN})"
    f"|(?<=\u0d4d)(?<!{WITH_A_CHILLU}\u0d4d)\u200d(?![{JOINERS}]*{INDIAN})"
    f"|(?<!{JOINING_SIGN})\u200c|\u200c(?![{JOINERS}]*{INDIAN})"
)

#: The Malayalam letters whose chillu form is also one letter of its own. Older text writes it with
#: three characters, the letter, the chandrakkala and U+200D, and it looks the same. Only U+0D28
#: before U+0D31 looks different, so there the three stay.
CHILLUS = {
    "\u0d15": "\u0d7f",
    "\u0d23": "\u0d7a",
    "\u0d28": "\u0d7b",
    "\u0d30": "\u0d7c",
    "\u0d32": "\u0d7d",
    "\u0d33": "\u0d7e",
}
OLD_CHILLU = re.compile("\u0d28\u0d4d\u200d(?!\u0d31)|[\u0d15\u0d23\u0d30\u0d32\u0d33]\u0d4d\u200d")

#: More that nobody can see, though Python calls it printable: the blank letters of Korean and
#: Khmer, the blank of Braille, and the marks that only choose the look of the letter before them.
BLANKS = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u2800\u3164\ufe00-\ufe0f\uffa0"
    "\U000e0100-\U000e01ef]"
)


def tidy(typed):
    """What a person typed or pasted, ready to save.

    Spaces at the ends and double spaces go, so a second copy cannot hide behind them.
    So does what nobody can see, like the marks a chat app puts around copied text, and what
    is left is empty when nothing can be seen. A letter that can be stored in one character or
    in more is kept in one (Unicode's NFC, and the chillu letters of Malayalam), so two names
    that look the same are the same.
    """
    seen = "".join(
        letter for letter in typed if letter.isprintable() or letter.isspace() or letter in JOINERS
    )
    seen = IDLE_JOINER.sub("", BLANKS.sub("", seen))
    seen = OLD_CHILLU.sub(lambda old: CHILLUS[old[0][0]], seen)
    return unicodedata.normalize("NFC", " ".join(seen.split()))


def tidy_lines(typed):
    """The same for a box of several lines, like an address: each line is tidied, and an empty one
    goes."""
    lines = (tidy(line) for line in typed.splitlines())
    return "\n".join(line for line in lines if line)


def one_spelling(column):
    """A name as PostgreSQL compares it: small letters, and one space between its words. So a
    unique constraint on it refuses the same name in other letters."""
    one_space = Func(F(column), Value(r"\s+"), Value(" "), Value("g"), function="REGEXP_REPLACE")
    return Lower(Trim(one_space))


#: What may stand around a word: every sign of a keyboard, and the long dashes.
SIGNS = f"{string.punctuation}\u2010\u2011\u2012\u2013\u2014\u2015"


def words_of(typed):
    """The words of a search or a name, in small letters, with no comma, dash or bracket at
    their ends. A list marks the same words that found its row."""
    words = (word.strip(SIGNS) for word in tidy(typed).casefold().split())
    return [word for word in words if word]


#: What a file's name may hold: plain letters, digits, spaces and dashes, so no phone, laptop or app
#: refuses it or writes it in its own way.
NOT_IN_A_FILE_NAME = re.compile(r"[^A-Za-z0-9 -]")
#: Every dash a person types or pastes becomes the plain one, and so does a slash, as in the number
#: of a bill.
DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212/"), "-")
#: Room for any customer and what follows, and short enough for every device.
FILE_NAME_LENGTH = 120


def file_words(typed):
    """Typed words as a file's name may hold them: an accent goes from its letter, and what is no
    plain letter or digit goes."""
    apart = unicodedata.normalize("NFKD", typed.translate(DASHES))
    return " ".join(NOT_IN_A_FILE_NAME.sub("", " ".join(apart.split())).split())


def named_file(whose, what):
    """The name of a paper's file, with no .pdf (PAPER-7): whose it is, in the words people typed,
    then what it is with its number. A long name is cut, never the number. A name with no plain
    letter, like one in Malayalam, is left out."""
    what = file_words(what)
    whose = " ".join(filter(None, map(file_words, whose)))
    return f"{whose[: FILE_NAME_LENGTH - len(what) - 1].strip()} {what}".strip()
