"""How the Users screen says when a person was last here (SIGN-39)."""

from datetime import timedelta

from django import template
from django.utils import timezone
from django.utils.formats import date_format, time_format
from django.utils.translation import gettext as _

from apps.users.services import VISIT_GAP

register = template.Library()


@register.filter
def last_here(person):
    """Like Now, Today, 9:20 AM, or 12 Nov 2026. Now is any time in the last 5 minutes, because a
    visit is written down at most that often (note_visit())."""
    if person.last_here_at is None:
        return _("Not signed in yet")
    if timezone.now() - person.last_here_at < VISIT_GAP:
        return _("Now")
    here = timezone.localtime(person.last_here_at)
    today = timezone.localdate()
    if here.date() == today:
        return _("Today, %(time)s") % {"time": time_format(here)}
    if here.date() == today - timedelta(days=1):
        return _("Yesterday, %(time)s") % {"time": time_format(here)}
    return date_format(here)
