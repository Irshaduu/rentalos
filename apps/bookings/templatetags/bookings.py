"""How the pages of bookings say a day and a change. No rules: what they show comes from the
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
        return f"₹{floatformat(value, '-2g')}"
    return floatformat(value, "0g") if isinstance(value, int) else value
