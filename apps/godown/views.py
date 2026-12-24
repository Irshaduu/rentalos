"""The pages of the godown: its timetable, Mark Out and its undo. Thin: from the request to a form,
a service and the answer (docs/ARCHITECTURE.md)."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.template.defaultfilters import floatformat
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
from apps.godown import selectors, services
from apps.godown.forms import LoadedForm
from apps.users.decorators import page

MARK_OUT = "godown.mark_out"


@page("godown.see_godown")
@require_safe
def godown(request):
    shown = selectors.timetable(request.business, request.branch, timezone.now())
    return render(request, "godown/godown.html", {"timetable": shown})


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
