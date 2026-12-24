"""The month some months away, and the day or the month that an address names
(apps/core/days.py)."""

from datetime import date

import pytest

from apps.core.days import day_named, month_away, month_named


def test_an_address_names_a_day_or_a_month():
    assert day_named("2026-12-28") == date(2026, 12, 28)
    assert month_named("2026-12") == date(2026, 12, 1)


@pytest.mark.parametrize("text", ["", "tomorrow", "2026-02-30", "2026-13", "28/12/2026", "\x00"])
def test_what_no_calendar_has_is_none(text):
    assert day_named(text) is None
    assert month_named(text) is None


def test_a_month_away_goes_over_the_new_year_from_any_day():
    assert month_away(date(2026, 1, 31), -1) == date(2025, 12, 1)
    assert month_away(date(2026, 12, 31), 1) == date(2027, 1, 1)
    assert month_away(date(2026, 12, 12), 0) == date(2026, 12, 1)
