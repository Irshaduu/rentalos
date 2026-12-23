"""How the pages of stock show pieces and names. No rules: the numbers come from the selectors."""

from django import template
from django.template.defaultfilters import floatformat
from django.utils.html import escape
from django.utils.safestring import mark_safe

from apps.stock.models import Why
from apps.stock.selectors import words_of

register = template.Library()

#: The least width of a part of the bar, so one piece of a thousand still shows, and the gap
#: between two parts. Both in percent of the bar.
LEAST, GAP = 1.2, 0.6


@register.filter
def bar_parts(standing):
    """The parts of the piece bar, each with its name, where it starts and how wide it is."""
    parts = [
        ("free", standing.available),
        ("held", standing.booked),
        ("out", standing.out),
        ("gone", standing.gone),
    ]
    parts = [(name, pieces) for name, pieces in parts if pieces]
    total = sum(pieces for _name, pieces in parts)
    # What the least widths take is shared out among all, so the bar is always exactly full.
    widths = [max(100 * pieces / total, LEAST + GAP) for _name, pieces in parts]
    shares = [100 * width / sum(widths) for width in widths]
    # The bar's own round end cuts the last part, so it has no gap after it.
    last = len(parts) - 1
    return [
        {
            "name": name,
            "x": f"{sum(shares[:place]):.2f}%",
            "width": f"{share - (GAP if place < last else 0):.2f}%",
        }
        for place, ((name, _pieces), share) in enumerate(zip(parts, shares, strict=True))
    ]


@register.filter
def with_its_way(change):
    """The pieces of a count change, with a plus or a minus. A first count is only a number."""
    pieces = floatformat(abs(change.pieces), "0g")
    if change.why == Why.FIRST:
        return pieces
    return f"{'+' if change.pieces > 0 else '\N{MINUS SIGN}'}{pieces}"


@register.filter
def marked(name, search):
    """A name with the typed words of a search marked in it. Every part of the name is escaped on
    its own."""
    lower = name.casefold()
    words = words_of(search)
    # A few letters of other languages change their length in small letters: then nothing is
    # marked, and the item is found all the same.
    if not words or len(lower) != len(name):
        return name
    lit = [False] * len(name)
    for word in words:
        start = lower.find(word)
        while start != -1:
            lit[start : start + len(word)] = [True] * len(word)
            start = lower.find(word, start + 1)
    shown = ""
    start = 0
    for end in range(1, len(name) + 1):
        if end == len(name) or lit[end] != lit[start]:
            part = escape(name[start:end])
            shown += f"<mark>{part}</mark>" if lit[start] else part
            start = end
    return mark_safe(shown)  # noqa: S308 (each part is escaped above)
