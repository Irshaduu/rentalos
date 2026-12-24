"""The pages of the godown: its timetable, its two papers, Mark Out and its undo. Thin: from the
request to a form, a service and the answer (docs/ARCHITECTURE.md)."""

import uuid

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_safe

from apps.bookings.models import Status
from apps.bookings.selectors import find_booking, look_at_bookings, short_beside, waiting_load
from apps.bookings.services import LoadChanged
from apps.bookings.views import to_the_booking, warn_left_short
from apps.core.forms import point_at_the_problem
from apps.core.htmx import render_box
from apps.core.pdf import pdf_answer
from apps.core.text import named_file
from apps.godown import selectors, services
from apps.godown.forms import LoadedForm
from apps.users.decorators import page
from apps.users.selectors import details_of, letterhead_files

MARK_OUT = "godown.mark_out"
PRINT_PAPERS = "godown.print_papers"

SHEET = "godown/loading_sheet.html"
DELIVERY = "godown/delivery_list.html"


@page("godown.see_godown")
@require_safe
def godown(request):
    shown = selectors.timetable(request.business, request.branch, timezone.now())
    return render(request, "godown/godown.html", {"timetable": shown})


# ---------------------------------------------------------------------------
# The Loading Sheet


@page(PRINT_PAPERS)
@require_safe
def loading_sheet(request, key):
    return _sheet_page(request, key)


def _sheet_page(request, key):
    """The sheet as it would print now. Nothing is a print until a button is tapped."""
    booking = find_booking(request.business, request.branch, key)
    sheet = selectors.loading_sheet(request.business, request.branch, booking)
    if sheet is None:
        # It left meanwhile, or was never booked: its page says so.
        return to_the_booking(request, booking)
    context = _sheet_context(request, sheet, copy=sheet.next_copy, printed_at=timezone.now())
    context |= {
        "paper": SHEET,
        # Each with a key of its own, so Print and then Download are two prints.
        "print_address": reverse("godown:print_sheet", args=[booking.pk, uuid.uuid7()]),
        "download_address": reverse("godown:print_sheet", args=[booking.pk, uuid.uuid7()]),
    }
    return render(request, "godown/loading_sheet_page.html", context)


@page(PRINT_PAPERS)
@require_http_methods(["GET", "POST"])
def print_sheet(request, key, new_key):
    """Keeps the print, and leads to its file (GODOWN-5). Opened by its address, it is the sheet's
    page."""
    if request.method == "GET":
        return _sheet_page(request, key)
    place = (request.business, request.branch)
    one = services.print_sheet(*place, key, new_key, request.user)
    if one is None:
        return redirect("godown:loading_sheet", key)
    way = "?download" if "download" in request.GET else ""
    return redirect(reverse("godown:sheet_file", args=[one.pk]) + way)


@page(PRINT_PAPERS)
@require_safe
def sheet_file(request, key):
    """The file of one print. One whose sheet changed since, or that left, is never made again: it
    would show the new pieces under the old time. Nor is one with a newer copy after it, because the
    highest copy is the right one."""
    place = (request.business, request.branch)
    one = selectors.find_print(*place, key)
    sheet = selectors.loading_sheet(*place, one.booking)
    if sheet is None or not sheet.is_print_of_now(one):
        return redirect("godown:loading_sheet", one.booking_id)
    context = _sheet_context(request, sheet, copy=one.copy, printed_at=one.made_at)
    return pdf_answer(request, SHEET, context, letterhead_files(context["details"]))


def _sheet_context(request, sheet, *, copy, printed_at):
    """`printed_at` also decides which Business details stand at the top: those of that moment."""
    booking = sheet.booking
    what = _("Loading Sheet %(number)s") % {"number": booking.number}
    if sheet.trip > 1:
        what = _("%(paper)s Trip %(trip)s") % {"paper": what, "trip": sheet.trip}
    if copy > 1:
        what = _("%(paper)s Copy %(copy)s") % {"paper": what, "copy": copy}
    return {
        "booking": booking,
        "sheet": sheet,
        "copy": copy,
        "printed_at": printed_at,
        "details": details_of(request.business, at=printed_at),
        "file_name": named_file([booking.customer.name], what),
    }


# ---------------------------------------------------------------------------
# The delivery list


@page(PRINT_PAPERS)
@require_safe
def delivery_list(request, key):
    booking = find_booking(request.business, request.branch, key)
    context = _delivery_context(request, booking)
    if context is None:
        # Nothing left yet, or its Out was undone: its page says so.
        return to_the_booking(request, booking)
    context |= {
        "paper": DELIVERY,
        "pdf_address": reverse("godown:delivery_file", args=[booking.pk]),
    }
    return render(request, "godown/delivery_list_page.html", context)


@page(PRINT_PAPERS)
@require_safe
def delivery_file(request, key):
    booking = find_booking(request.business, request.branch, key)
    context = _delivery_context(request, booking)
    if context is None:
        return redirect("godown:delivery_list", key)
    return pdf_answer(request, DELIVERY, context, letterhead_files(context["details"]))


def _delivery_context(request, booking):
    shown = selectors.delivery_list(request.business, request.branch, booking)
    if shown is None:
        return None
    what = _("Delivery list %(number)s") % {"number": booking.number}
    return {
        "booking": booking,
        "delivery": shown,
        "details": details_of(request.business),
        "file_name": named_file([booking.customer.name], what),
    }


# ---------------------------------------------------------------------------
# Mark Out


@page(MARK_OUT)
@require_http_methods(["GET", "POST"])
def mark_out(request, key):
    """Marks the load that waits Out (GODOWN-6): everything with one tap, or with the counts that
    were typed (GODOWN-7). `load` says what the box showed, so a booking that changed meanwhile is
    looked at again."""
    place = (request.business, request.branch)
    booking = find_booking(*place, key)
    load = waiting_load(*place, booking)
    if request.method == "GET":
        if not load.parts:
            # Marked meanwhile, or never booked: its page says so.
            return to_the_booking(request, booking)
        return _out_box(request, booking, LoadedForm(load=load))
    if load.parts and request.POST.get("load") != load.mark:
        return _load_changed(request, booking)
    everything = "everything" in request.POST
    form = LoadedForm(None if everything else request.POST, load=load)
    if not (everything or form.is_valid()):
        point_at_the_problem(form)
        return _out_box(request, booking, form, is_open=True, status=422)
    short_before = short_beside(*place, booking, timezone.now())
    try:
        out, done_now = services.mark_out(
            *place, key, request.user, mark=load.mark, loaded=None if everything else form.loaded()
        )
    except LoadChanged:
        return _load_changed(request, booking)
    except ValidationError as refused:
        # Cancelled or counted meanwhile.
        messages.error(request, " ".join(refused.messages))
        return to_the_booking(request, booking)
    return _marked_out(request, booking, out, done_now, short_before)


def _out_box(request, booking, form, *, is_open=False, changed="", status=200):
    """`is_open`: the lines are shown, not behind their tap. `changed` says why the box is there
    again when nobody typed anything wrong."""
    context = {
        "booking": booking,
        "load": form.load,
        "form": form,
        "is_open": is_open,
        "changed": changed,
        # The paper that the load was ticked on is not right any more (GODOWN-5).
        "old_sheet": selectors.old_sheets(request.business, request.branch, [booking]).get(
            booking.pk
        ),
    }
    return render_box(request, "godown/out_box.html", context, status)


def _load_changed(request, booking):
    """The box again, with the load as it is now and the counts that this person typed."""
    place = (request.business, request.branch)
    said = " ".join(LoadChanged().messages)
    booking = find_booking(*place, booking.pk)
    load = waiting_load(*place, booking)
    if not load.parts:
        messages.error(request, said)
        return to_the_booking(request, booking)
    form = LoadedForm.opened_again(request.POST, load=load)
    is_open = "everything" not in request.POST
    return _out_box(request, booking, form, is_open=is_open, changed=said, status=422)


def _marked_out(request, booking, out, done_now, short_before):
    if not done_now:
        messages.info(request, _("It was marked Out already."))
        return to_the_booking(request, booking)
    place, now = (request.business, request.branch), timezone.now()
    pieces = selectors.pieces_of_out(*place, out)
    if booking.status == Status.OUT:
        said = ngettext(
            "The second trip is Out, with %(n)s piece.",
            "The second trip is Out, with %(n)s pieces.",
            pieces,
        )
    else:
        said = ngettext("It is Out, with %(n)s piece.", "It is Out, with %(n)s pieces.", pieces)
    messages.success(request, said % {"n": floatformat(pieces, "0g")})
    _ask_for_a_count(request, out, now)
    warn_left_short(request, booking, now, before=short_before)
    return to_the_booking(request, booking)


def _ask_for_a_count(request, out, now):
    """The truck is real, so the count in Stock is what is wrong (GODOWN-8)."""
    found = selectors.more_than_there(request.business, request.branch, out, now)
    if not found:
        return
    names = ", ".join(
        _("%(item)s (%(n)s more)") % {"item": one.item.name, "n": floatformat(one.pieces, "0g")}
        for one in found
    )
    said = _("More left than the stock says is there: %(items)s. Count them, and change the count.")
    messages.warning(request, said % {"items": names})


# ---------------------------------------------------------------------------
# Undo


@page(MARK_OUT)
@require_http_methods(["GET", "POST"])
def undo_out(request, key):
    """Asks, then undoes a wrong Mark Out (GODOWN-9)."""
    place = (request.business, request.branch)
    out = selectors.find_out(*place, key)
    booking = out.booking
    if request.method == "GET":
        if out != selectors.last_out(*place, booking) or booking.status != Status.OUT:
            # Undone or counted meanwhile, or another load left: its page says so.
            return to_the_booking(request, booking)
        context = {"out": out, "booking": booking, "pieces": selectors.pieces_of_out(*place, out)}
        return render_box(request, "godown/undo_out_box.html", context)
    short_before = short_beside(*place, booking, timezone.now())
    try:
        undone, done_now = services.undo_out(*place, key, request.user)
    except ValidationError as refused:
        messages.error(request, " ".join(refused.messages))
        return to_the_booking(request, booking)
    if done_now:
        _undone(request, undone.booking, short_before)
    else:
        messages.info(request, _("It was undone already."))
    return to_the_booking(request, booking)


def _undone(request, booking, short_before):
    place, now = (request.business, request.branch), timezone.now()
    if booking.status == Status.BOOKED:
        messages.success(request, _("Undone. It is Booked again."))
    else:
        messages.success(request, _("Undone. The second trip waits again."))
    short = look_at_bookings(*place, [booking], now)[booking.pk].pieces_short_in_red
    if short:
        said = ngettext("It is %(n)s piece short now.", "It is %(n)s pieces short now.", short)
        messages.warning(request, said % {"n": floatformat(short, "0g")})
    warn_left_short(request, booking, now, before=short_before)
