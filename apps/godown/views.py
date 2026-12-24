"""The pages of the godown: its timetable, its papers, Mark Out, the return check, what is missing
or broken with its bill, and what was borrowed. Thin: from the request to a form, a service and the
answer (docs/ARCHITECTURE.md)."""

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
from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import asks_for_a_part, render_box
from apps.core.pdf import pdf_answer
from apps.core.text import named_file
from apps.godown import selectors, services
from apps.godown.forms import (
    BorrowedPriceForm,
    CameBackForm,
    CountForm,
    FoundForm,
    GiveBackForm,
    LoadedForm,
)
from apps.godown.models import Step
from apps.users.decorators import page
from apps.users.selectors import details_of, letterhead_files

MARK_OUT = "godown.mark_out"
PRINT_PAPERS = "godown.print_papers"
CHECK_RETURN = "godown.check_return"
MARK_CAME_BACK = "godown.mark_came_back"
GIVE_BACK = "godown.give_back"
SEND_DAMAGE_BILL = "godown.send_damage_bill"

SHEET = "godown/loading_sheet.html"
DELIVERY = "godown/delivery_list.html"
DAMAGE = "godown/damage_bill.html"


@page("godown.see_godown")
@require_safe
def godown(request):
    """The timetable, then what is missing or broken, and what its owner waits for (BORROW-4)."""
    place = (request.business, request.branch)
    context = {
        "timetable": selectors.timetable(*place, timezone.now()),
        "gone": selectors.all_gone(*place),
        "to_give_back": [one for one in selectors.to_give_back(*place) if one.pieces],
    }
    return render(request, "godown/godown.html", context)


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
    return mark_out_box(request, key, leave=to_the_booking)


def mark_out_box(request, key, *, leave, back=""):
    """Marks the load that waits Out (GODOWN-6): everything with one tap, or with the counts that
    were typed (GODOWN-7). `load` says what the box showed, so a booking that changed meanwhile is
    looked at again.

    `leave` answers once the box is done. Another box that opens this one, like Home's, gives its
    own address as `back`, so the person goes back to it."""
    place = (request.business, request.branch)
    booking = find_booking(*place, key)
    load = waiting_load(*place, booking)
    if request.method == "GET":
        if not load.parts:
            # Marked meanwhile, or never booked: its page says so.
            return leave(request, booking)
        return _out_box(request, booking, LoadedForm(load=load), back)
    if load.parts and request.POST.get("load") != load.mark:
        return _load_changed(request, booking, leave, back)
    everything = "everything" in request.POST
    form = LoadedForm(None if everything else request.POST, load=load)
    if not (everything or form.is_valid()):
        point_at_the_problem(form)
        return _out_box(request, booking, form, back, is_open=True, status=422)
    short_before = short_beside(*place, booking, timezone.now())
    try:
        out, done_now = services.mark_out(
            *place, key, request.user, mark=load.mark, loaded=None if everything else form.loaded()
        )
    except LoadChanged:
        return _load_changed(request, booking, leave, back)
    except ValidationError as refused:
        # Cancelled or counted meanwhile.
        messages.error(request, " ".join(refused.messages))
        return leave(request, booking)
    _say_it_is_out(request, booking, out, done_now, short_before)
    return leave(request, booking)


def _out_box(request, booking, form, back, *, is_open=False, changed="", status=200):
    """`is_open`: the lines are shown, not behind their tap. `changed` says why the box is there
    again when nobody typed anything wrong."""
    context = {
        "booking": booking,
        "load": form.load,
        "form": form,
        "is_open": is_open,
        "changed": changed,
        "address": request.path,
        "box_before": back,
        # The paper that the load was ticked on is not right any more (GODOWN-5).
        "old_sheet": selectors.old_sheets(request.business, request.branch, [booking]).get(
            booking.pk
        ),
    }
    return render_box(request, "godown/out_box.html", context, status)


def _load_changed(request, booking, leave, back):
    """The box again, with the load as it is now and the counts that this person typed."""
    place = (request.business, request.branch)
    said = " ".join(LoadChanged().messages)
    booking = find_booking(*place, booking.pk)
    load = waiting_load(*place, booking)
    if not load.parts:
        messages.error(request, said)
        return leave(request, booking)
    form = LoadedForm.opened_again(request.POST, load=load)
    is_open = "everything" not in request.POST
    return _out_box(request, booking, form, back, is_open=is_open, changed=said, status=422)


def _say_it_is_out(request, booking, out, done_now, short_before):
    if not done_now:
        messages.info(request, _("It was marked Out already."))
        return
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
    items = [line.line.item for line in selectors.lines_of_out(*place, out) if line.line]
    said = _("More left than the stock says is there: %(items)s. Count them, and change the count.")
    _ask_for_a_count(request, items, said, now)
    warn_left_short(request, booking, now, before=short_before)


def _ask_for_a_count(request, items, said, now):
    """The truck and the count of what came back are real, so the count in Stock is what is wrong
    (GODOWN-8, GODOWN-17)."""
    found = selectors.more_than_there(request.business, request.branch, items, now)
    if not found:
        return
    names = ", ".join(
        _("%(item)s (%(n)s more)") % {"item": one.item.name, "n": floatformat(one.pieces, "0g")}
        for one in found
    )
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


# ---------------------------------------------------------------------------
# The return check


@page(CHECK_RETURN)
@require_safe
def return_check(request, key, new_key=None):
    """The page that counts everything that came back (GODOWN-12), the first time or again
    (GODOWN-17). It makes the key of its count, or keeps the one that its address has."""
    place = (request.business, request.branch)
    booking = find_booking(*place, key)
    if new_key and selectors.saved_check(*place, booking, new_key):
        # Saved, and its answer never came: the booking's page says so.
        return to_the_booking(request, booking)
    if refused := selectors.why_no_count(*place, booking):
        messages.warning(request, refused)
        return to_the_booking(request, booking)
    load = selectors.load_to_count(*place, booking)
    return _count_page(request, booking, new_key, CountForm(load=load))


@page(CHECK_RETURN)
@require_http_methods(["GET", "POST"])
def save_count(request, key, new_key):
    """Saves a count. A refused one comes back with everything that was typed, so nobody counts
    twice."""
    if request.method == "GET":
        return return_check(request, key, new_key)
    place = (request.business, request.branch)
    booking = find_booking(*place, key)
    before = selectors.saved_check(*place, booking, new_key)
    form = _sent_count(request, booking)
    if before is not None:
        if form.is_valid() and form.counts() == selectors.counts_of(*place, before):
            # The same tap sent twice.
            return _counted(request, booking)
        # An old page with something else typed on it is another count.
        new_key = None
    if not form.is_valid():
        return _count_page(request, booking, new_key, form)
    short_before = short_beside(*place, booking, timezone.now())
    try:
        services.check_return(
            *place,
            key,
            new_key or uuid.uuid7(),
            request.user,
            counts=form.counts(),
            after=request.POST.get("after", ""),
        )
    except ValidationError as refused:
        # What it is counted against can be another load by now.
        booking = find_booking(*place, key)
        form = _sent_count(request, booking)
        # A load that changed at that very moment has its own words in the form.
        if form.is_valid() or not isinstance(refused, LoadChanged):
            refuse(form, refused)
        return _count_page(request, booking, new_key, form)
    return _counted(request, booking, short_before)


def _sent_count(request, booking):
    load = selectors.load_to_count(request.business, request.branch, booking)
    return CountForm(request.POST, load=load)


def _count_page(request, booking, new_key, form):
    point_at_the_problem(form)
    context = {"booking": booking, "form": form, "new_key": new_key or uuid.uuid7()}
    part = "#count_form" if asks_for_a_part(request) else ""
    status = 422 if form.errors else 200
    return render(request, f"godown/return_check.html{part}", context, status=status)


def _counted(request, booking, short_before=None):
    """`short_before` is None for a tap that was saved already. Draft-Saved tells the device that it
    need not keep the counts any more (static/js/draft.js)."""
    place = (request.business, request.branch)
    gone = selectors.gone_of(*place, booking)
    said = []
    if gone.missing:
        said.append(_("%(n)s missing") % {"n": floatformat(gone.missing, "0g")})
    if gone.broken:
        said.append(_("%(n)s broken") % {"n": floatformat(gone.broken, "0g")})
    if said:
        messages.warning(request, _("Counted: %(gone)s.") % {"gone": ", ".join(said)})
    else:
        messages.success(request, _("Counted. Everything came back."))
    if short_before is not None:
        now = timezone.now()
        items = [line.item for line in selectors.load_to_count(*place, booking).lines]
        said = _(
            "More pieces are out, missing or broken than the stock has: %(items)s. Count them, and "
            "change the count."
        )
        _ask_for_a_count(request, items, said, now)
        warn_left_short(request, booking, now, before=short_before)
    response = to_the_booking(request, booking)
    response["Draft-Saved"] = "true"
    return response


# ---------------------------------------------------------------------------
# Missing pieces that come back


@page(MARK_CAME_BACK)
@require_http_methods(["GET", "POST"])
def came_back(request, key, new_key):
    """Marks missing pieces as come back, some or all, whole or broken (GODOWN-19)."""
    place = (request.business, request.branch)
    row = selectors.find_gone(*place, key)
    booking = row.count.booking
    if selectors.steps_sent_with(*place, new_key):
        return _came_back_before(request, row, new_key)
    missing = selectors.still_missing(*place, row)
    if request.method == "GET" and (not missing or booking.status != Status.BACK):
        # Marked, counted again or billed meanwhile: its page says so.
        return to_the_booking(request, booking)
    form = CameBackForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        try:
            services.came_back(*place, key, new_key, request.user, **form.pieces())
        except ValidationError as refused:
            refuse(form, refused)
        else:
            messages.success(request, _marked_as_come_back(row, form.pieces()))
            return to_the_booking(request, booking)
    point_at_the_problem(form)
    context = {"form": form, "row": row, "booking": booking, "missing": missing, "key": new_key}
    return render_box(request, "godown/came_back_box.html", context, 422 if form.errors else 200)


def _marked_as_come_back(row, pieces):
    whole, broken = (floatformat(pieces[name], "0g") for name in ("whole", "broken"))
    if not pieces["broken"] and row.borrowed:
        # Never stock, so nobody can promise it (BORROW-2).
        said = ngettext(
            "Saved: %(whole)s came back whole. Give it back to its owner.",
            "Saved: %(whole)s came back whole. Give them back to their owner.",
            pieces["whole"],
        )
        return said % {"whole": whole}
    if not pieces["broken"]:
        return _("Saved: %(whole)s came back whole, and can be promised again.") % {"whole": whole}
    if not pieces["whole"]:
        return _("Saved: %(broken)s came back broken.") % {"broken": broken}
    return _("Saved: %(whole)s came back whole, and %(broken)s broken.") % {
        "whole": whole,
        "broken": broken,
    }


def _came_back_before(request, row, new_key):
    """A form whose key is saved already. The same numbers are the same tap sent twice. Anything
    else is an old page brought back by Back, which saved nothing."""
    if request.method == "POST":
        form = CameBackForm(request.POST)
        saved = selectors.steps_sent_with(request.business, request.branch, new_key)
        same = form.is_valid() and form.pieces() == selectors.CameBack(saved).pieces
        if same and not saved[0].undone_at:
            messages.success(request, _marked_as_come_back(row, form.pieces()))
        else:
            _nothing_new_was_saved(request)
    return to_the_booking(request, row.count.booking)


def _nothing_new_was_saved(request):
    said = _("Nothing new was saved: this form was used already. Open it once more from here.")
    messages.warning(request, said)


@page(MARK_CAME_BACK)
@require_http_methods(["GET", "POST"])
def undo_came_back(request, key):
    """Asks, then undoes what one save marked as come back (GODOWN-24), or as found after the final
    bill (GODOWN-21). `key` is one step's."""
    place = (request.business, request.branch)
    step = selectors.find_step(*place, key)
    booking = step.gone.count.booking
    is_found = step.step == Step.FOUND
    if request.method == "GET":
        if step.undone_at or (booking.status != Status.BACK and not is_found):
            return to_the_booking(request, booking)
        steps = selectors.steps_sent_with(*place, step.send_key)
        context = {"came_back": selectors.CameBack(steps), "booking": booking}
        return render_box(request, "godown/undo_came_back_box.html", context)
    short_before = short_beside(*place, booking, timezone.now())
    try:
        _steps, done_now = services.undo_came_back(*place, key, request.user)
    except ValidationError as refused:
        messages.error(request, " ".join(refused.messages))
        return to_the_booking(request, booking)
    if done_now and is_found:
        messages.success(request, _("Undone. They are charged, and out of the stock again."))
        # Nothing of this booking holds them now, so warn_left_short() would name nobody.
        short_now = short_beside(*place, booking, timezone.now())
        if any(short > short_before.get(line, 0) for line, short in short_now.items()):
            said = _("%(item)s is short now for another booking. Availability says on which day.")
            messages.warning(request, said % {"item": step.gone.name})
    elif done_now:
        messages.success(request, _("Undone. They are missing again."))
        warn_left_short(request, booking, timezone.now(), before=short_before)
    else:
        messages.info(request, _("It was undone already."))
    return to_the_booking(request, booking)


@page(MARK_CAME_BACK)
@require_http_methods(["GET", "POST"])
def found(request, key, new_key):
    """Marks charged pieces as found after the final bill (GODOWN-21). The charge stays."""
    place = (request.business, request.branch)
    row = selectors.find_gone(*place, key)
    booking = row.count.booking
    before = selectors.steps_sent_with(*place, new_key)
    if before:
        return _found_before(request, row, before[0])
    charged = selectors.still_charged(*place, row)
    if request.method == "GET" and not charged:
        # Found, or the bill was cancelled, meanwhile: its page says so.
        return to_the_booking(request, booking)
    form = FoundForm(request.POST if request.method == "POST" else None, initial={"pieces": 1})
    if form.is_valid():
        try:
            services.mark_found(*place, key, new_key, request.user, **form.cleaned_data)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _marked_as_found(request, row, form.cleaned_data["pieces"])
    point_at_the_problem(form)
    context = {"form": form, "row": row, "booking": booking, "charged": charged, "key": new_key}
    return render_box(request, "godown/found_box.html", context, 422 if form.errors else 200)


def _marked_as_found(request, row, pieces):
    shown = {"n": floatformat(pieces, "0g")}
    if row.borrowed:
        # Never stock, so nobody can promise it (BORROW-2).
        said = ngettext(
            "Saved: %(n)s was found. Give it back to its owner.",
            "Saved: %(n)s were found. Give them back to their owner.",
            pieces,
        )
    else:
        said = ngettext(
            "Saved: %(n)s was found, and is in the stock again.",
            "Saved: %(n)s were found, and are in the stock again.",
            pieces,
        )
    messages.success(request, said % shown)
    return to_the_booking(request, row.count.booking)


def _found_before(request, row, before):
    """As _came_back_before()."""
    if request.method == "POST":
        form = FoundForm(request.POST)
        same = form.is_valid() and form.cleaned_data["pieces"] == before.pieces
        if same and before.step == Step.FOUND and not before.undone_at:
            return _marked_as_found(request, row, before.pieces)
        _nothing_new_was_saved(request)
    return to_the_booking(request, row.count.booking)


# ---------------------------------------------------------------------------
# A borrowed item


@page(GIVE_BACK)
@require_http_methods(["GET", "POST"])
def give_back(request, key, new_key):
    """Marks pieces of a borrowed item as given back to their owner (BORROW-4). The box opens with
    all that is left, because that is the usual answer."""
    place = (request.business, request.branch)
    borrowed = selectors.find_borrowed(*place, key)
    booking = borrowed.booking
    before = selectors.saved_given_back(*place, borrowed, new_key)
    if before is not None:
        return _given_back_before(request, booking, before)
    left = sum(
        one.pieces
        for one in selectors.to_give_back(*place, count__booking=booking, borrowed=borrowed)
    )
    if request.method == "GET" and not left:
        return to_the_booking(request, booking)
    form = GiveBackForm(
        request.POST if request.method == "POST" else None, initial={"pieces": left}
    )
    if form.is_valid():
        try:
            services.give_back(*place, key, new_key, request.user, **form.cleaned_data)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _gave_back(request, booking, form.cleaned_data["pieces"])
    point_at_the_problem(form)
    context = {"form": form, "borrowed": borrowed, "booking": booking, "left": left, "key": new_key}
    return render_box(request, "godown/give_back_box.html", context, 422 if form.errors else 200)


def _gave_back(request, booking, pieces):
    said = ngettext(
        "Saved: %(n)s piece went back to its owner.",
        "Saved: %(n)s pieces went back to their owner.",
        pieces,
    )
    messages.success(request, said % {"n": floatformat(pieces, "0g")})
    return to_the_booking(request, booking)


def _given_back_before(request, booking, before):
    """As _came_back_before()."""
    if request.method == "POST":
        form = GiveBackForm(request.POST)
        same = form.is_valid() and form.cleaned_data["pieces"] == before.pieces
        if same and not before.undone_at:
            return _gave_back(request, booking, before.pieces)
        _nothing_new_was_saved(request)
    return to_the_booking(request, booking)


@page(GIVE_BACK)
@require_http_methods(["GET", "POST"])
def undo_give_back(request, key):
    """Asks, then undoes one time that pieces were marked as given back."""
    place = (request.business, request.branch)
    given = selectors.find_given_back(*place, key)
    booking = given.borrowed.booking
    if request.method == "GET":
        if given.undone_at:
            return to_the_booking(request, booking)
        context = {"given": given, "booking": booking}
        return render_box(request, "godown/undo_give_back_box.html", context)
    _given, done_now = services.undo_give_back(*place, key, request.user)
    if done_now:
        messages.success(request, _("Undone. Their owner still waits for them."))
    else:
        messages.info(request, _("It was undone already."))
    return to_the_booking(request, booking)


@page("godown.set_borrowed_price")
@require_http_methods(["GET", "POST"])
def borrowed_price(request, key):
    """Types what one piece of a borrowed item costs when it is missing or broken (GODOWN-23)."""
    place = (request.business, request.branch)
    borrowed = selectors.find_borrowed(*place, key)
    booking = borrowed.booking
    if request.method == "GET" and booking.status != Status.BACK:
        return to_the_booking(request, booking)
    form = BorrowedPriceForm(
        request.POST if request.method == "POST" else None,
        initial={"price": selectors.price_of_borrowed(*place, borrowed)},
    )
    if form.is_valid():
        price = form.cleaned_data["price"]
        try:
            services.set_borrowed_price(*place, key, request.user, price=price)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            said = _("Saved. One %(item)s costs %(price)s.")
            shown = f"₹{floatformat(price, '-2g')}"
            messages.success(request, said % {"item": borrowed.name, "price": shown})
            return to_the_booking(request, booking)
    point_at_the_problem(form)
    context = {"form": form, "borrowed": borrowed, "booking": booking}
    return render_box(request, "godown/price_box.html", context, 422 if form.errors else 200)


# ---------------------------------------------------------------------------
# The Missing & Damage bill


@page(SEND_DAMAGE_BILL)
@require_safe
def damage_bill(request, key):
    """The bill as it prints, with the ways to send it (PAPER-13)."""
    booking = find_booking(request.business, request.branch, key)
    context = _damage_context(request, booking)
    if context is None:
        return to_the_booking(request, booking)
    context |= {
        "paper": DAMAGE,
        "pdf_address": reverse("godown:damage_file", args=[booking.pk]),
    }
    return render(request, "godown/damage_bill_page.html", context)


@page(SEND_DAMAGE_BILL)
@require_safe
def damage_file(request, key):
    booking = find_booking(request.business, request.branch, key)
    context = _damage_context(request, booking)
    if context is None:
        return to_the_booking(request, booking)
    return pdf_answer(request, DAMAGE, context, letterhead_files(context["details"]))


def _damage_context(request, booking):
    """None when there is no bill to send: all of it came back meanwhile, or the final bill is made.
    Or an item has no price yet, and then a notice names it (GODOWN-22). The booking's page says the
    rest."""
    shown = selectors.damage_bill(request.business, request.branch, booking, now=timezone.now())
    if shown is None:
        return None
    if shown.why_not:
        messages.warning(request, shown.why_not)
        return None
    return {
        "booking": booking,
        "shown": shown,
        "details": shown.details,
        "file_name": shown.file_name,
    }
