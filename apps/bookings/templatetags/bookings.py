"""How the pages with a booking say a day and a change. No rules: what they show comes from the
selectors."""

from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple

from django import template
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.bookings.models import What
from apps.core.money import in_rupees
from apps.core.phones import shown_phone

register = template.Library()


class DayTag(NamedTuple):
    #: today, tomorrow or later: the colour of the word.
    tone: str
    word: str


@register.filter
def day_tag(booking):
    """How near the event of a booking is. One that goes on for several days is Today on each of
    them."""
    today = timezone.localdate()
    if booking.first_day <= today <= booking.last_day:
        return DayTag("today", _("Today"))
    if booking.first_day < today:
        days = (today - booking.last_day).days
        return DayTag("later", ngettext("%(n)s day ago", "%(n)s days ago", days) % {"n": days})
    days = (booking.first_day - today).days
    if days == 1:
        return DayTag("tomorrow", _("Tomorrow"))
    return DayTag("later", ngettext("In %(n)s day", "In %(n)s days", days) % {"n": days})


@register.filter
def short_day(moment, is_far=False):
    """The day of a stop in few words, for a card: Today, Tomorrow, Yesterday, a weekday when it is
    less than a week away, or its date. `is_far` always gives the date."""
    return _short_day(moment, str, is_far)


@register.filter
def short_day_inside(moment):
    """The same, inside a sentence: loading tomorrow, or loading Sat."""
    return _short_day(moment, str.lower)


def _short_day(moment, written, is_far=False):
    day = _day_of(moment)
    away = (day - timezone.localdate()).days
    if abs(away) <= 1:
        return written(_near(away))
    return date_format(day, "D" if abs(away) < 7 and not is_far else "D j M")


@register.filter
def full_day(moment):
    """A day as a box says it: Today, Sat 12 Dec. With its year only when it is another year."""
    return _full_day(moment, str)


@register.filter
def full_day_inside(moment):
    """The same, inside a sentence: today, Sat 12 Dec."""
    return _full_day(moment, str.lower)


def _full_day(moment, written):
    day, today = _day_of(moment), timezone.localdate()
    date_of_it = date_format(day, "D j M" if day.year == today.year else "D j M Y")
    near = _near((day - today).days)
    return f"{written(near)}, {date_of_it}" if near else date_of_it


def _near(away):
    return {0: _("Today"), 1: _("Tomorrow"), -1: _("Yesterday")}.get(away, "")


def _day_of(moment):
    # A time is a day too, so it is asked first.
    return timezone.localdate(moment) if isinstance(moment, datetime) else moment


@register.filter
def before(change):
    """What a changed thing was, in words (BOOK-17)."""
    return _in_words(change, change.was())


@register.filter
def after(change):
    """What it is now."""
    return _in_words(change, change.is_now())


def _in_words(change, value):
    if value in ("", None):
        return _("Not set")
    if change.what == What.CONTACT_PHONE:
        return shown_phone(value)
    # A time is a day too, so it is asked first.
    if isinstance(value, datetime):
        return date_format(timezone.localtime(value), "D j M, g:i A")
    if isinstance(value, date):
        return date_format(value, "D j M Y")
    if isinstance(value, Decimal):
        return in_rupees(value)
    return floatformat(value, "0g") if isinstance(value, int) else value
