"""The pages of the bookings: the list, one estimate or booking with its boxes, and the customers.
Thin: from the request to a form, a service and the answer (docs/ARCHITECTURE.md).

The customers' pages are here and not in `customers`, because they show bookings too.
"""

import uuid
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_safe

from apps.bookings import selectors, services
from apps.bookings.cards import cards_of
from apps.bookings.forms import CancelForm, FollowUpForm, MapLinkForm, TimeBackForm
from apps.bookings.models import Status
from apps.bookings.paid import paid_so_far
from apps.bookings.times import next_usual_back
from apps.core.days import month_named
from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import asks_for_a_part, render_box, whole_page_to
from apps.core.money import in_rupees
from apps.core.pdf import pdf_answer, was_tapped
from apps.core.text import tidy
from apps.customers import selectors as customer_selectors
from apps.customers import services as customer_services
from apps.customers.forms import CustomerForm, EditCustomerForm, RightOneForm
from apps.users.decorators import page
from apps.users.selectors import letterhead_files

SEE_MONEY = "bookings.see_money"
SAVE_ESTIMATE = "bookings.save_estimate"
EDIT_BOOKING = "bookings.edit_booking"
SEND_ESTIMATE = "bookings.send_estimate"

ESTIMATE_PAPER = "bookings/estimate_paper.html"


# ---------------------------------------------------------------------------
# The list


@page("bookings.see_bookings")
@require_safe
def bookings(request):
    """The calls that are due, then the estimates and bookings by month. Its address keeps the
    search, the chip, and how far back what is over is shown. An ask from inside the page, like the
    search as it is typed, gets only what changes."""
    until = month_named(request.GET.get("until", ""))
    listed = selectors.booking_list(
        request.business,
        request.branch,
        now=timezone.now(),
        search=request.GET.get("q", ""),
        show=request.GET.get("show", ""),
        until=until,
        with_calls=request.user.has_perm(SAVE_ESTIMATE),
        with_money=request.user.has_perm(SEE_MONEY),
    )
    # The first chip is what the page opens with, so it stands in no address.
    show = "" if listed.picked.key == selectors.OPEN else listed.picked.key
    over = listed.over
    context = {
        "listed": listed,
        "show": show,
        "chips": [
            {
                "name": chip.name,
                "address": _bookings_address(
                    listed.search, "" if chip.key == selectors.OPEN else chip.key
                ),
                "count": chip.count,
                "lit": chip.lit,
            }
            for chip in listed.chips
        ],
        "cleared": _bookings_address(show=show),
        "older": _bookings_address(listed.search, show, over.next_until) if over.left else "",
        "new_key": uuid.uuid7(),
    }
    if asks_for_a_part(request):
        answer = render(request, "bookings/bookings.html#list_answer", context)
        answer["HX-Replace-Url"] = _bookings_address(listed.search, show, until)
        return answer
    return render(request, "bookings/bookings.html", context)


def _bookings_address(search="", show="", until=None):
    asked = {"q": search, "show": show, "until": until and f"{until:%Y-%m}"}
    query = urlencode({key: value for key, value in asked.items() if value})
    return reverse("bookings:bookings") + (f"?{query}" if query else "")


# ---------------------------------------------------------------------------
# One estimate or booking


@page("bookings.open_booking")
@require_safe
def booking(request, key):
    return _booking_page(request, key)


def _booking_page(request, key):
    now = timezone.now()
    shown = selectors.booking_page(
        request.business,
        request.branch,
        key,
        now=now,
        with_money=request.user.has_perm(SEE_MONEY),
    )
    context = {
        "shown": shown,
        "booking": shown.booking,
        "cards": cards_of(shown.booking, request.user, now),
        "call_key": uuid.uuid7(),
        "copy_key": uuid.uuid7(),
        # An estimate and a booking each ask their own permission (ROLE-20, ROLE-22).
        "may_edit": may_edit(request.user, shown.booking),
    }
    return render(request, "bookings/booking.html", context)


def may_edit(user, booking):
    """Whether this person may change what can still change of it (BOOK-15): nothing of a cancelled
    one, and of one with a final bill only what its borrowed items cost us."""
    if booking.status == Status.CANCELLED:
        return False
    if not user.has_perm(SAVE_ESTIMATE if booking.status == Status.ESTIMATE else EDIT_BOOKING):
        return False
    if booking.status != Status.BILLED:
        return True
    return bool(selectors.borrowed_of(booking.business, booking.branch, booking))


def to_the_booking(request, saved):
    return whole_page_to(request, reverse("bookings:booking", args=[saved.pk]))


def drop_unread_notices(request):
    """Drops what an earlier answer said when it never came, on a weak signal. The same form sent
    again says it once more, and anything else would read as if it were about this send."""
    storage = messages.get_messages(request)
    # Reading them drops them for the next page.
    list(storage)
    # Django keeps what was read for the rest of this request, so this page would still show it.
    storage._loaded_data = []


def warn_left_short(request, booking, now, *, before):
    """Names the bookings that this save left short (AVAIL-15). It is said after the save, because
    what is true is never refused. `before` is what short_beside() said before it."""
    left_short = selectors.left_short(request.business, request.branch, booking, now, before=before)
    names = [
        ngettext(
            "%(who)s, booking %(number)s (%(n)s piece)",
            "%(who)s, booking %(number)s (%(n)s pieces)",
            left.pieces,
        )
        % {
            "who": left.booking.customer.name,
            "number": left.booking.number,
            "n": floatformat(left.pieces, "0g"),
        }
        for left in left_short
    ]
    if names:
        messages.warning(request, _("Short now: %(names)s.") % {"names": "; ".join(names)})


@page("bookings.make_booking")
@require_http_methods(["GET", "POST"])
def book(request, key):
    """Makes an estimate a booking (BOOK-12). Its answer is the booking's page again: when pieces
    are short, that page names each item and who holds it (AVAIL-13), as things stand now. Opened by
    its address, it is that page."""
    if request.method == "GET":
        return _booking_page(request, key)
    try:
        made, done_now = services.make_it_a_booking(
            request.business, request.branch, key, request.user
        )
    except services.PiecesShort:
        messages.error(request, _("It was not booked: some pieces are short. See below."))
    except ValidationError as refused:
        why = " ".join(refused.messages)
        messages.error(request, _("It was not booked. %(why)s") % {"why": why})
    else:
        if not done_now:
            drop_unread_notices(request)
        # From an old page it may be Out by now. Then its page says so itself.
        if made.status == Status.BOOKED:
            messages.success(request, it_is_booked(made))
    return redirect("bookings:booking", key)


def it_is_booked(booking):
    leaves = date_format(timezone.localtime(booking.loading_at), "D j M, g:i A")
    return _("It is booked. Its pieces are held from %(time)s.") % {"time": leaves}


@page(SEND_ESTIMATE)
@require_http_methods(["GET", "POST"])
def estimate_paper(request, key):
    """The estimate as it prints, with the ways to send it (PAPER-10). The page posts here when
    Share is tapped, because a phone shares a file that it has already: that tap is the day it was
    sent (BOOK-11)."""
    place = (request.business, request.branch)
    found = selectors.find_booking(*place, key)
    if request.method == "POST":
        services.keep_sent_day(*place, key)
        return HttpResponse(status=204)
    if found.status != Status.ESTIMATE:
        # Booked or cancelled meanwhile: its page says so.
        return to_the_booking(request, found)
    context = _estimate_context(request, found) | {
        "booking": found,
        "paper": ESTIMATE_PAPER,
        "pdf_address": reverse("bookings:estimate_file", args=[key]),
        "sent_address": request.path,
    }
    return render(request, "bookings/estimate_paper_page.html", context)


@page(SEND_ESTIMATE)
@require_safe
def estimate_file(request, key):
    """The same paper as a file. The first one that a person asked for with a tap says the day it
    was sent (BOOK-11)."""
    place = (request.business, request.branch)
    found = selectors.find_booking(*place, key)
    if found.status != Status.ESTIMATE:
        return to_the_booking(request, found)
    context = _estimate_context(request, found)
    answer = pdf_answer(request, ESTIMATE_PAPER, context, letterhead_files(context["details"]))
    # After the file is made: one that failed was sent to nobody.
    if was_tapped(request):
        services.keep_sent_day(*place, key)
    return answer


def _estimate_context(request, found):
    shown = selectors.estimate_paper(request.business, request.branch, found, now=timezone.now())
    return {"shown": shown, "details": shown.details, "file_name": shown.file_name}


@page(SAVE_ESTIMATE)
@require_http_methods(["GET", "POST"])
def follow_up(request, key, new_key):
    """After a call: what the customer said, and when to call again (FOLLOW-2)."""
    place = (request.business, request.branch)
    found = selectors.find_booking(*place, key)
    before = selectors.saved_follow_up(*place, found, new_key)
    if before is not None:
        return _called_before(request, found, before)
    now = timezone.now()
    if request.method == "GET" and not selectors.is_waiting(found, now):
        # Booked or cancelled meanwhile, or its date has passed: its page says so.
        return to_the_booking(request, found)
    form = _follow_up_form(request, found, now)
    if form.is_valid():
        typed = form.cleaned_data
        try:
            saved, _saved_now = services.call_again(
                *place, key, new_key, request.user, call_on=typed["call_on"], said=typed["said"]
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _called(request, found, saved)
    point_at_the_problem(form)
    context = {"form": form, "booking": found, "new_key": new_key}
    return render_box(request, "bookings/follow_up_box.html", context, 422 if form.errors else 200)


def _follow_up_form(request, found, now):
    data = request.POST if request.method == "POST" else None
    return FollowUpForm(data, booking=found, today=timezone.localdate(now))


def _called(request, found, saved):
    said = _("Saved. Call again on %(day)s.") % {"day": date_format(saved.call_on, "D j M")}
    messages.success(request, said)
    return to_the_booking(request, found)


def _called_before(request, found, before):
    """A form whose key is saved already. The same boxes are the same tap sent twice, and get the
    same answer. Anything else is an old page brought back by Back, which saved nothing."""
    if request.method == "POST":
        form = _follow_up_form(request, found, timezone.now())
        if form.is_valid():
            typed = form.cleaned_data
            if (typed["call_on"], tidy(typed["said"])) == (before.call_on, before.last_said or ""):
                return _called(request, found, before)
        messages.warning(
            request,
            _(
                "Nothing new was saved: this form was used already. Press Call again later for "
                "another call."
            ),
        )
    return to_the_booking(request, found)


@page("bookings.cancel_booking")
@require_http_methods(["GET", "POST"])
def cancel(request, key):
    """Asks why, then cancels an estimate or a booking (BOOK-20)."""
    place = (request.business, request.branch)
    found = selectors.find_booking(*place, key)
    if request.method == "GET" and not found.can_be_cancelled:
        return to_the_booking(request, found)
    form = CancelForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        try:
            cancelled, done_now = services.cancel_booking(
                *place, key, request.user, **form.cleaned_data
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            if done_now:
                messages.success(request, _said_cancelled(_paid_so_far(request, cancelled)))
            else:
                messages.info(request, _("It was cancelled already."))
            return to_the_booking(request, cancelled)
    point_at_the_problem(form)
    context = {
        "form": form,
        "booking": found,
        "pieces": selectors.pieces_held(*place, found) if found.status == Status.BOOKED else 0,
        "paid": _paid_so_far(request, found),
    }
    return render_box(request, "bookings/cancel_box.html", context, 422 if form.errors else 200)


def _paid_so_far(request, found):
    """What was paid on it so far, for a role that sees money (ROLE-18)."""
    if not request.user.has_perm(SEE_MONEY):
        return Decimal(0)
    return paid_so_far(request.business, request.branch, [found])[found.pk]


def _said_cancelled(paid):
    said = _("Cancelled. It is kept, with why.")
    if paid <= 0:
        return said
    waits = _("%(paid)s was paid on it, and waits in Accounts for the Owner or the Accountant.")
    return f"{said} {waits % {'paid': in_rupees(paid)}}"


@page("bookings.save_map_link")
@require_http_methods(["GET", "POST"])
def map_link(request, key):
    return map_link_box(request, key, leave=to_the_booking)


def map_link_box(request, key, *, leave, back=""):
    """Adds or changes the map link of a booking's venue, for every booking there (VENUE-3). The
    page says for which venue it was opened: the booking may have another one by now.

    `leave` answers once the box is done. Another box that opens this one, like Home's, gives its
    own address as `back`, so the person goes back to it."""
    found = selectors.find_booking(request.business, request.branch, key)
    venue = found.venue
    if venue is None:
        return leave(request, found)
    form = MapLinkForm(request.POST if request.method == "POST" else None, venue=venue)
    if form.is_valid():
        if request.POST.get("venue") != str(venue.pk):
            form.add_error(None, _("This booking has another venue now. Look at it, then save."))
        else:
            changes = form.changes()
            if changes:
                services.save_map_link(request.business, venue.pk, changes["map_link"])
                said = _("Saved. Every booking at %(venue)s has this map link now.")
                messages.success(request, said % {"venue": venue})
            else:
                messages.info(request, _("Nothing changed, so nothing was saved."))
            return leave(request, found)
    point_at_the_problem(form)
    context = {"form": form, "booking": found, "address": request.path, "box_before": back}
    return render_box(request, "bookings/map_link_box.html", context, 422 if form.errors else 200)


@page("bookings.give_time_back")
@require_http_methods(["GET", "POST"])
def time_back(request, key):
    """Gives a load that is Out a new expected back time (GODOWN-10), then names the bookings it
    leaves short (AVAIL-15). Another booking that waits for this load opens the box too, with its
    own key in `for`: the box leads back there, where its pieces are looked at again (AVAIL-13)."""
    place = (request.business, request.branch)
    found = selectors.find_booking(*place, key)
    opened_from = _booking_in(request, "for") or found
    if request.method == "GET" and found.status != Status.OUT:
        # Counted or undone meanwhile.
        return to_the_booking(request, opened_from)
    now = timezone.now()
    form = TimeBackForm(
        request.POST if request.method == "POST" else None,
        now=now,
        # A time that has passed is no answer any more.
        initial={"back_at": found.back_at if now < found.back_at else next_usual_back(now)},
    )
    if form.is_valid():
        short_before = selectors.short_beside(*place, found, now)
        try:
            saved = services.give_time_back(
                *place, key, request.user, back_at=form.cleaned_data["back_at"]
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            said = _("Saved. Booking %(number)s is expected back on %(time)s.")
            back = date_format(timezone.localtime(saved.back_at), "D j M, g:i A")
            messages.success(request, said % {"number": saved.number, "time": back})
            warn_left_short(request, saved, timezone.now(), before=short_before)
            return to_the_booking(request, opened_from)
    point_at_the_problem(form)
    context = {"form": form, "booking": found, "opened_from": opened_from}
    return render_box(request, "bookings/time_back_box.html", context, 422 if form.errors else 200)


def _booking_in(request, name):
    """The booking that the address names, or None."""
    try:
        key = uuid.UUID(request.GET.get(name, ""))
    except ValueError:
        return None
    return selectors.saved_booking(request.business, request.branch, key)


# ---------------------------------------------------------------------------
# The customers


@page("customers.see_customers")
@require_safe
def customers(request):
    """Every customer, by name. Its address keeps the search. An ask from inside the page, like the
    search as it is typed, gets only what changes."""
    listed = customer_selectors.customer_list(request.business, search=request.GET.get("q", ""))
    place = (request.business, request.branch)
    counts = selectors.how_many_bookings(*place)
    owed = selectors.owed_by_customers(*place) if request.user.has_perm(SEE_MONEY) else {}
    context = {
        "listed": listed,
        "rows": [(one, counts[one.pk], owed.get(one.pk)) for one in listed.customers],
        "new_key": uuid.uuid7(),
    }
    if asks_for_a_part(request):
        answer = render(request, "bookings/customers.html#list_answer", context)
        answer["HX-Replace-Url"] = _list_address(listed.search)
        return answer
    return render(request, "bookings/customers.html", context)


def _list_address(search):
    address = reverse("bookings:customers")
    return f"{address}?{urlencode({'q': search})}" if search else address


@page("customers.see_customers")
@require_safe
def customer(request, key):
    found = customer_selectors.find_customer(request.business, key)
    months = selectors.bookings_of_customer(
        request.business,
        request.branch,
        found,
        now=timezone.now(),
        with_money=request.user.has_perm(SEE_MONEY),
    )
    context = {
        "customer": found,
        "months": months,
        # The balances that its rows show, so the two never differ (CUST-6).
        "owes": sum(row.status.to_pay or 0 for month in months for row in month.rows),
        "new_key": uuid.uuid7(),
    }
    return render(request, "bookings/customer.html", context)


@page("customers.save_customer")
@require_http_methods(["GET", "POST"])
def new_customer(request, key):
    """Adds a customer, and goes on to their page."""
    saved = customer_selectors.saved_customer(request.business, key)
    if saved is not None:
        return _added_before(request, saved)
    form = CustomerForm(request.POST if request.method == "POST" else None)
    who_has_it = None
    if request.method == "POST" and form.is_valid():
        try:
            added, _now = customer_services.add_customer(request.business, key, **form.cleaned_data)
        except ValidationError as refused:
            refuse(form, refused)
            who_has_it = getattr(refused, "customer", None)
        else:
            return _added(request, added)
    context = {"form": form, "key": key, "who_has_it": who_has_it}
    return _customer_box(request, context)


def _customer_box(request, context):
    form = context["form"]
    point_at_the_problem(form)
    status = 422 if form.errors else 200
    return render_box(request, "bookings/customer_box.html", context, status)


def _added(request, added):
    messages.success(request, _("Saved. %(name)s is in your customers.") % {"name": added.name})
    return _to_the_customer(request, added)


def _to_the_customer(request, saved):
    return whole_page_to(request, reverse("bookings:customer", args=[saved.pk]))


def _added_before(request, saved):
    """A form whose key is saved already. The same boxes are the same tap sent twice, and get the
    same answer. Anything else is an old page brought back by Back, which saved nothing."""
    if request.method == "POST":
        form = CustomerForm(request.POST)
        if form.is_valid() and _is_this_customer(form.cleaned_data, saved):
            return _added(request, saved)
        messages.warning(
            request,
            _(
                "Nothing new was saved: this form already added %(name)s. Press Add customer for "
                "the next one."
            )
            % {"name": saved.name},
        )
        return whole_page_to(request, reverse("bookings:customers"))
    return _to_the_customer(request, saved)


def _is_this_customer(typed, saved):
    return {name: tidy(value) for name, value in typed.items()} == {
        name: getattr(saved, name) for name in typed
    }


@page("customers.save_customer")
@require_http_methods(["GET", "POST"])
def edit_customer(request, key):
    saved = customer_selectors.find_customer(request.business, key)
    form = EditCustomerForm(request.POST if request.method == "POST" else None, customer=saved)
    who_has_it = None
    if request.method == "POST" and form.is_valid():
        changes = form.changes()
        try:
            changed = customer_services.edit_customer(request.business, key, changes=changes)
        except ValidationError as refused:
            refuse(form, refused)
            who_has_it = getattr(refused, "customer", None)
        else:
            if changes:
                said = _("Saved. %(name)s is changed.") % {"name": changed.name}
                messages.success(request, said)
            else:
                messages.info(request, _("Nothing changed, so nothing was saved."))
            return _to_the_customer(request, changed)
    context = {"form": form, "customer": saved, "who_has_it": who_has_it}
    return _customer_box(request, context)


@page("customers.save_customer")
@require_http_methods(["GET", "POST"])
def put_together(request, key):
    """Puts a customer that was typed twice together with the right one (CUST-8), and goes on to
    that one. While a name is typed, the page asks this address who matches."""
    form = RightOneForm(
        request.POST if request.method == "POST" else None, business=request.business
    )
    if form.is_valid():
        try:
            # Before the customer is looked for: at a second tap it is on no list any more.
            right, _done_now = services.put_together(
                request.business, key, form.cleaned_data["right"].pk, request.user
            )
        except ValidationError as refused:
            if customer_selectors.saved_customer(request.business, key) is None:
                # Somebody put it together with another one meanwhile, so it has no box any more.
                messages.error(request, " ".join(refused.messages))
                return whole_page_to(request, reverse("bookings:customers"))
            refuse(form, refused)
        else:
            said = _("Put together. Every booking of both is here now.")
            messages.success(request, said)
            return _to_the_customer(request, right)
    wrong = customer_selectors.find_customer(request.business, key)
    # The search and the pick come along with both forms, so neither is lost by the other.
    asked = request.POST if request.method == "POST" else request.GET
    search, picked = asked.get("q", ""), asked.get("right", "")
    context = {
        "form": form,
        "customer": wrong,
        "to_pick": customer_selectors.right_ones(
            request.business, wrong, search=search, picked=picked
        ),
        "picked": picked,
        "search": tidy(search),
    }
    if asks_for_a_part(request) and "q" in request.GET:
        return render(request, "bookings/put_together_box.html#right_ones", context)
    status = 422 if form.errors else 200
    return render_box(request, "bookings/put_together_box.html", context, status)
