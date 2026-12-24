"""A day or a month that an address names. Anybody can type one there, so what no calendar has is
None, and the page then shows its usual one."""

from django.utils.dateparse import parse_date


def day_named(text):
    """The day in a text like 2026-12-28, or None."""
    try:
        return parse_date(text)
    except ValueError:
        return None


def month_named(text):
    """The first day of the month in a text like 2026-12, or None."""
    return day_named(f"{text}-01")
