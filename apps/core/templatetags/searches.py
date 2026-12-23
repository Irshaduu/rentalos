"""How a list shows what a search found (docs/DESIGN.md, The screens)."""

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

from apps.core.text import words_of

register = template.Library()


@register.filter
def marked(name, search):
    """A name with the typed words of a search marked in it. Every part of the name is escaped on
    its own."""
    lower = name.casefold()
    words = words_of(search)
    # A few letters of other languages change their length in small letters: then nothing is
    # marked, and the row is found all the same.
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
