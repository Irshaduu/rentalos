"""New estimate and Edit: one form in the order of a phone call (docs/rules/bookings.md, BOOK-3 to
BOOK-19).

Every button of the form sends the whole form to its own address, with what it asks for in `do`. A
send with no `do` saves. htmx gets only what changed (`answer` in estimate_form.html), and with no
script the same button loads the page again. What the boxes mean: typed_booking.py.
"""

import uuid
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from apps.bookings import selectors, services
from apps.bookings.models import HOLDING, Status
from apps.bookings.typed_booking import NEW_CUSTOMER, USUAL_EVENTS, TypedBooking, key_of
from apps.bookings.views import (
    EDIT_BOOKING,
    SAVE_ESTIMATE,
    it_is_booked,
    may_edit,
    to_the_booking,
    warn_left_short,
)
from apps.core.days import day_named
from apps.core.htmx import asks_for_a_part
from apps.customers.selectors import customers_of
from apps.stock.selectors import DAYS_AHEAD
from apps.users.decorators import page
from apps.users.services import forget_notices

FORM_PAGE = "bookings/estimate_form.html"
MAKE_BOOKING = "bookings.make_booking"
SAVE_CUSTOMER = "customers.save_customer"

#: What saves the form: the plain send, and the button for a yes on the first call (BOOK-13).
SAVE, BOOK = "", "book"


@page(SAVE_ESTIMATE)
@require_http_methods(["GET", "POST"])
def new_estimate(request, key):
    """Makes an estimate, or a booking at once (BOOK-3, BOOK-13). Its address can name a customer,
    a day, or an earlier one to copy (BOOK-10)."""
    place = (request.business, request.branch)
    address = reverse("bookings:new_estimate", args=[key])
    now = timezone.now()
    if request.method == "GET":
        saved = selectors.saved_booking(*place, key)
        if saved is not None:
            return to_the_booking(request, saved)
        return _show(request, TypedBooking.new(*place, now=now, **_opens_with(request)), address)

    typed, asked = _as_sent(request, now=now)
    if asked not in (SAVE, BOOK):
        # Before the key: it only shows, and the last ask can come after the form is saved.
        typed.do(asked)
        return _show(request, typed, address)
    booked = asked == BOOK
    if booked and not request.user.has_perm(MAKE_BOOKING):
        raise PermissionDenied
    saved = selectors.saved_booking(*place, key)
    if saved is not None:
        return _made_before(request, typed, saved, booked)
    if typed.is_ready():
        try:
            made, is_made_now = services.make_estimate(
                *place, key, request.user, booked=booked, **typed.to_make()
            )
        except ValidationError as refused:
            typed.refused_by(refused, timezone.now())
        else:
            if is_made_now:
                return _made(request, made, booked)
            # Two sends met, and the other one was first.
            return _made_before(request, typed, made, booked)
    return _show_refused(request, typed, address)


def _as_sent(request, **more):
    """The form as it was sent, and what its button asks for. A customer is added in place only by
    who may add one (ROLE-19)."""
    # With no script a browser ends a line with two characters, where a saved text has one.
    boxes = {name: value.replace("\r\n", "\n") for name, value in request.POST.items()}
    typed = TypedBooking(request.business, request.branch, boxes, **more)
    asked = request.POST.get("do", SAVE)
    adds_customer = typed.new_customer is not None or asked == NEW_CUSTOMER
    if adds_customer and not request.user.has_perm(SAVE_CUSTOMER):
        raise PermissionDenied
    return typed, asked


def _opens_with(request):
    """What the address of a new estimate names. A customer or a day that cannot be is left out."""
    place = (request.business, request.branch)
    if copied := key_of(request.GET.get("copy")):
        return {"copied": selectors.to_copy(*place, copied)}
    customer = key_of(request.GET.get("customer"))
    return {
        "customer": customers_of(request.business).filter(pk=customer).first(),
        "day": _day_asked(request),
    }


def _day_asked(request):
    """The day in the address, when a new event can be on it (BOOK-3)."""
    day = day_named(request.GET.get("day", ""))
    today = timezone.localdate()
    return day if day and today <= day <= today + timedelta(days=DAYS_AHEAD) else None


def _made(request, made, booked):
    if booked:
        messages.success(request, it_is_booked(made))
    else:
        said = _("Saved. It is estimate %(number)s, not booked yet.") % {"number": made.number}
        messages.success(request, said)
    return to_the_booking(request, made)


def _made_before(request, typed, saved, booked):
    """A form whose key is saved already. The same boxes are the same tap sent twice, and get the
    same answer (BOOK-14). Anything else is another estimate, typed on a page that was used already:
    a second tab with the same address, or an old page brought back by Back. That form comes back
    with everything typed in it, and its next save makes a new one."""
    is_the_same = typed.is_saved_as(saved)
    forget_notices(request)
    if not is_the_same:
        typed.begin_a_new_one(saved)
        address = reverse("bookings:new_estimate", args=[uuid.uuid7()])
        answer = _show_refused(request, typed, address)
        if asks_for_a_part(request):
            answer["HX-Replace-Url"] = address
        return answer
    if booked == (saved.status == Status.BOOKED):
        return _made(request, saved, booked)
    said = _(
        "Nothing new was saved: this form already made number %(number)s. This is how it is now."
    )
    messages.warning(request, said % {"number": saved.number})
    return to_the_booking(request, saved)


@page(SAVE_ESTIMATE)
@require_http_methods(["GET", "POST"])
def edit(request, key):
    """Changes an estimate or a booking, in what can still change of it (BOOK-15, BOOK-16)."""
    place = (request.business, request.branch)
    address = reverse("bookings:edit", args=[key])
    booking = selectors.find_booking(*place, key)
    now = timezone.now()
    if request.method == "GET":
        if not may_edit(request.user, booking):
            # It is over by now: its page says so.
            return to_the_booking(request, booking)
        return _show(request, TypedBooking.saved(*place, booking, now=now), address)

    typed, asked = _as_sent(request, now=now, booking=booking)
    if asked:
        typed.do(asked)
        return _show(request, typed, address)
    if not may_edit(request.user, booking):
        if not request.user.has_perm(EDIT_BOOKING):
            raise PermissionDenied
        return _over_by_now(request, booking)
    if typed.is_ready():
        asked_for = typed.to_change()
        # A new time back of a load that is Out can leave others short (AVAIL-15).
        moves_back = "back_at" in asked_for["changes"] and booking.status in HOLDING
        short_before = selectors.short_beside(*place, booking, now) if moves_back else None
        try:
            changed, is_changed = services.change_booking(*place, key, request.user, **asked_for)
        except ValidationError as refused:
            typed.refused_by(refused, timezone.now())
            if not may_edit(request.user, typed.booking):
                return _over_by_now(request, typed.booking)
        else:
            _changed(request, changed, is_changed, asked_for, short_before)
            return to_the_booking(request, changed)
    return _show_refused(request, typed, address)


def _over_by_now(request, booking):
    """The booking was cancelled, or its bill was made, since this page was opened."""
    said = _("Not saved: it is %(status)s now. This is how it is.")
    messages.warning(request, said % {"status": booking.get_status_display()})
    return to_the_booking(request, booking)


def _changed(request, changed, is_changed, asked_for, short_before):
    if not is_changed:
        messages.info(request, _("Nothing changed, so nothing was saved."))
        return
    messages.success(request, _("Saved. What changed is kept under Changes."))
    if changed.status != Status.OUT:
        return
    if asked_for["pieces"] or any("pieces" in edit.now for edit in asked_for["borrowed"].values()):
        _say_what_waits(request, changed)
    if short_before is not None:
        warn_left_short(request, changed, timezone.now(), before=short_before)


def _say_what_waits(request, changed):
    """What is added once it is Out leaves with a second trip (GODOWN-11)."""
    waits = selectors.waiting_load(request.business, request.branch, changed).pieces
    if waits:
        said = ngettext(
            "%(n)s piece waits for a second trip. The godown marks it Out when it leaves.",
            "%(n)s pieces wait for a second trip. The godown marks them Out when they leave.",
            waits,
        )
        messages.info(request, said % {"n": floatformat(waits, "0g")})


# ---------------------------------------------------------------------------
# The answers


def _show(request, typed, address):
    """The page, or only what changed when htmx asks from inside it."""
    is_ask = request.method == "POST" and asks_for_a_part(request)
    return _answer(request, typed, address, part="#answer" if is_ask else "")


def _show_refused(request, typed, address):
    typed.point_at_the_problems()
    part = "#estimate_form" if asks_for_a_part(request) else ""
    return _answer(request, typed, address, part=part, status=422)


def _answer(request, typed, address, *, part, status=200):
    context = {"typed": typed, "address": address, "usual_events": USUAL_EVENTS}
    return render(request, f"{FORM_PAGE}{part}", context, status=status)
