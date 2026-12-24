"""The pages that look across every part. Thin: from the request to a selector and the answer
(docs/ARCHITECTURE.md)."""

import uuid
from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_safe

from apps.core.days import day_named, month_named
from apps.core.htmx import asks_for_a_part
from apps.home.selectors import month_calendar
from apps.stock.selectors import last_day_to_pick, stock_on_day
from apps.users.decorators import page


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
