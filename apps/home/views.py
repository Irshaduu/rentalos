"""The pages that look across every part. Thin: from the request to a selector and the answer
(docs/ARCHITECTURE.md)."""

import uuid
from datetime import timedelta
from urllib.parse import urlencode

from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_safe

from apps.bookings.models import HOLDING
from apps.bookings.selectors import borrowed_of, find_booking, waiting_load
from apps.bookings.views import SEE_MONEY, map_link_box, to_the_booking
from apps.core.days import day_named, month_away, month_named
from apps.core.htmx import asks_for_a_part, render_box
from apps.godown.selectors import next_steps, old_sheets
from apps.godown.views import CHECK_RETURN, MARK_OUT, mark_out_box
from apps.home.overview import overview_of
from apps.home.selectors import (
    MONTHS_EACH_WAY,
    coming_events,
    day_box,
    event_card,
    month_calendar,
)
from apps.stock.selectors import last_day_to_pick, stock_on_day
from apps.users.decorators import page

SEE_EVENTS_BY_DAY = "home.see_events_by_day"
SEE_LATE_LOADS = "home.see_late_loads"

#: htmx tells the page under the box, and the coming events there ask for themselves again
#: (home.html).
EVENTS_CHANGED = '{"events-changed": {"target": "body"}}'


# ---------------------------------------------------------------------------
# Home


@page(every_member=True)
@require_safe
def home(request):
    """The month at a glance, then the events from today on (HOME-1). Its address keeps the month
    and how far the list was asked for. An ask from inside the page, like the next part, gets only
    what changes."""
    place = (request.business, request.branch)
    now = timezone.now()
    today = timezone.localdate(now)
    calendar = month_calendar(
        *place,
        month_named(request.GET.get("month", "")) or today,
        now=now,
        first=month_away(today, -MONTHS_EACH_WAY),
        last=month_away(today, MONTHS_EACH_WAY),
        of_loads=not request.user.has_perm(SEE_EVENTS_BY_DAY),
        with_late_loads=request.user.has_perm(SEE_LATE_LOADS),
        with_money=request.user.has_perm(SEE_MONEY),
    )
    coming = coming_events(*place, now=now, until=day_named(request.GET.get("until", "")))
    kept_until = "" if coming.is_first_part else coming.until.isoformat()

    def address(month=calendar.month, until=kept_until):
        """This page with one of these changed. What it opens with stands in no address."""
        asked = {"month": "" if month == today.replace(day=1) else f"{month:%Y-%m}", "until": until}
        query = urlencode({key: value for key, value in asked.items() if value})
        return reverse("home:home") + (f"?{query}" if query else "")

    context = {
        "today": today,
        "calendar": calendar,
        "days": [(day, _address_of_day(day.date)) for day in calendar.days],
        "ringed": today,
        "month_before": calendar.before and address(month=calendar.before),
        "month_after": calendar.after and address(month=calendar.after),
        "to_today": address(month=today.replace(day=1)),
        "coming": coming,
        "kept_until": kept_until,
        "more": coming.later and address(until=coming.next_until.isoformat()),
    }
    if asks_for_a_part(request):
        answer = render(request, "home/home.html#list_answer", context)
        answer["HX-Replace-Url"] = address()
        return answer
    return render(request, "home/home.html", context)


def _address_of_day(day):
    return f"{reverse('home:day')}?day={day.isoformat()}"


@page(every_member=True)
@require_safe
def day(request):
    """One day of the calendar (HOME-6). A day the calendar does not reach shows the nearest one."""
    now = timezone.now()
    today = timezone.localdate(now)
    first = month_away(today, -MONTHS_EACH_WAY)
    last = month_away(today, MONTHS_EACH_WAY + 1) - timedelta(days=1)
    asked = day_named(request.GET.get("day", "")) or today
    shown = day_box(
        request.business,
        request.branch,
        min(max(asked, first), last),
        now=now,
        of_loads=not request.user.has_perm(SEE_EVENTS_BY_DAY),
        with_late_loads=request.user.has_perm(SEE_LATE_LOADS),
        with_money=request.user.has_perm(SEE_MONEY),
    )
    return render_box(request, "home/day_box.html", {"shown": shown})


@page(every_member=True)
@require_safe
def event(request, key):
    return _event_box(request, key)


def _event_box(request, key):
    """The card of an event, opened up. One that is not booked or out any more has no card: its page
    says what became of it."""
    booking = find_booking(request.business, request.branch, key)
    if booking.status not in HOLDING:
        return to_the_booking(request, booking)
    place = (request.business, request.branch)
    now = timezone.now()
    card, borrowed = event_card(*place, booking, now=now), borrowed_of(*place, booking)
    context = {
        "card": card,
        "booking": booking,
        "borrowed": borrowed,
        "item_count": len(card.look.lines) + len(borrowed),
        "borrowed_pieces": sum(one.pieces for one in borrowed),
    }
    context |= _next_step(request, booking, now)
    return render_box(request, "home/event_box.html", context)


def _next_step(request, booking, now):
    """What the godown does next with this event, on the day it is due or after, for a role that
    does it (HOME-5). The template shows each role only its own doors."""
    user, place = request.user, (request.business, request.branch)
    if not (user.has_perm(MARK_OUT) or user.has_perm(CHECK_RETURN)):
        return {}
    step = next_steps(*place, [booking], now)[booking.pk]
    if not step.is_due:
        return {}
    return {
        "step": step,
        "second_trip": waiting_load(*place, booking) if step.is_second else None,
        "old_sheet": old_sheets(*place, [booking]).get(booking.pk),
    }


@page("bookings.save_map_link")
@require_http_methods(["GET", "POST"])
def map_link(request, key):
    """The map link of an event's place, over Home. The event's box comes after it (VENUE-3)."""
    back = reverse("home:event", args=[key])
    return map_link_box(request, key, leave=_back_to_the_event, back=back)


@page(MARK_OUT)
@require_http_methods(["GET", "POST"])
def mark_out(request, key):
    """Mark Out, over Home. The event's box comes after it, and Home under it is up to date."""
    back = reverse("home:event", args=[key])
    return mark_out_box(request, key, leave=_back_to_the_event, back=back)


def _back_to_the_event(request, booking):
    if not asks_for_a_part(request):
        return redirect("home:event", booking.pk)
    # Read again: what the box saved came after this one was read.
    answer = _event_box(request, booking.pk)
    answer["HX-Trigger"] = EVENTS_CHANGED
    return answer


# ---------------------------------------------------------------------------
# Availability


@page("home.see_availability")
@require_safe
def availability(request):
    """What is available of every item on the picked day, under the calendar that picks it. Its
    address keeps the day, the month, the search and the category. An ask from inside the page, like
    the search as it is typed, gets only what changes."""
    place = (request.business, request.branch)
    now = timezone.now()
    today, last_day = timezone.localdate(now), last_day_to_pick(now)
    listed = stock_on_day(
        *place,
        now=now,
        day=day_named(request.GET.get("day", "")),
        search=request.GET.get("q", ""),
        category=request.GET.get("category", ""),
    )
    calendar = month_calendar(
        *place,
        month_named(request.GET.get("month", "")) or listed.day,
        now=now,
        first=today,
        last=last_day,
    )
    picked = str(listed.picked.pk) if listed.picked else ""

    def address(day=listed.day, month=calendar.month, search=listed.search, category=picked):
        """This page with one of these changed. What it opens with stands in no address."""
        asked = {
            "day": "" if day == today else day.isoformat(),
            "month": "" if month in (None, day.replace(day=1)) else f"{month:%Y-%m}",
            "q": search,
            "category": category,
        }
        query = urlencode({key: value for key, value in asked.items() if value})
        return reverse("home:availability") + (f"?{query}" if query else "")

    context = {
        "listed": listed,
        "today": today,
        "calendar": calendar,
        "days": [
            (day, address(day=day.date, month=None) if today <= day.date <= last_day else "")
            for day in calendar.days
        ],
        "ringed": listed.day,
        "month_before": calendar.before and address(month=calendar.before),
        "month_after": calendar.after and address(month=calendar.after),
        "to_today": address(day=today, month=None),
        "picked": picked,
        "new_key": uuid.uuid7(),
        "chips": [
            {
                "name": chip.category.name if chip.category else _("All"),
                "address": address(category=chip.key),
                "count": chip.count,
                "lit": chip.lit,
            }
            for chip in listed.chips
        ],
        "in_all": address(category=""),
        "cleared": address(search=""),
        "every_item": address(search="", category=""),
    }
    if asks_for_a_part(request):
        answer = render(request, "home/availability.html#list_answer", context)
        answer["HX-Replace-Url"] = address()
        return answer
    return render(request, "home/availability.html", context)


# ---------------------------------------------------------------------------
# Overview


@page("home.see_overview")
@require_safe
def overview(request):
    """What needs the Owner, then one month in money (docs/rules/overview.md). Its address keeps the
    month. An ask from inside the page, for another month or after a save in a box over it, gets
    everything again but the frame, and the page takes what it needs of it."""
    shown = overview_of(
        request.business,
        request.branch,
        now=timezone.now(),
        month=month_named(request.GET.get("month", "")),
    )
    month = shown.month
    this_month = reverse("home:overview")

    def address(first):
        return f"{this_month}?month={first:%Y-%m}"

    # Whether each button of the month is in this answer. htmx sends the pressed one by this name.
    has_button = {
        "a#month-now": not month.is_now,
        "a#month-before": month.before,
        "a#month-after": month.after,
    }
    context = {
        "shown": shown,
        "this_month": this_month,
        "month_before": month.before and address(month.before),
        "month_after": month.after and address(month.after),
        "lost_button": not has_button.get(request.headers.get("HX-Source"), True),
    }
    if asks_for_a_part(request):
        answer = render(request, "home/overview.html#answer", context)
        answer["HX-Replace-Url"] = this_month if month.is_now else address(month.first)
        return answer
    return render(request, "home/overview.html", context)
