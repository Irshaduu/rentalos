"""Days and months: the month some months away, and the day or the month that an address names.
Anybody can type one there, so what no calendar has is None, and the page then shows its usual
one."""

from datetime import date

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


def month_away(day, step):
    """The first day of the month this many months after the one of this day, or before it."""
    months = day.year * 12 + day.month - 1 + step
    return date(months // 12, months % 12 + 1, 1)
