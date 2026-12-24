"""The page of a final bill, with its boxes and its paper (docs/rules/bills.md, BILL-3 to
BILL-13).

Every button of the form sends the whole form to the page's own address, with what it asks for in
`do`, like the form of an estimate. Making the bill asks first, in a box: only that box has the
address that makes it.
"""

import uuid
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_safe

from apps.bills import selectors, services
from apps.bills.forms import BillForm, CancelBillForm
from apps.bills.models import TAKES_CHARGES
from apps.bills.views import from_accounts
from apps.bookings.models import Status
from apps.bookings.selectors import find_booking
from apps.bookings.views import to_the_booking
from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import asks_for_a_part, render_box, whole_page_to
from apps.core.pdf import pdf_answer
from apps.users.decorators import page
from apps.users.selectors import letterhead_files

SAVE_CHARGES = "bills.save_charges"
GIVE_DISCOUNT = "bills.give_discount"
MAKE_BILL = "bills.make_final_bill"
SEND_BILL = "bills.send_final_bill"
CANCEL_BILL = "bills.cancel_final_bill"

FORM_PAGE = "bills/final_bill_form.html"
PAPER = "bills/final_bill_paper.html"

#: What the buttons of the form ask for. The first one only adds up again.
LOOK, SAVE, MAKE = "look", "save", "make"


@page(SAVE_CHARGES)
@require_http_methods(["GET", "POST"])
def final_bill(request, key):
    """The final bill of a booking: the form until it is made, then the bill with its balance and
    its paper. Before the booking is Back, only its extra charges can be typed (BILL-4)."""
    found = find_booking(request.business, request.branch, key)
    if request.method == "GET":
        return _bill_page(request, found)
    asked = request.POST.get("do", LOOK)
    form = _form(request, found, request.POST)
    if asked == LOOK:
        return _show_the_sums(request, found, form)
    if found.status not in TAKES_CHARGES:
        said = _("Nothing was saved: it is %(status)s now. This is how it is.")
        messages.warning(request, said % {"status": found.get_status_display()})
        return _to_the_bill(request, found)
    if form.is_valid():
        return _save(request, found, form) if asked == SAVE else _ask(request, found, form)
    return _refused(request, found, form)


def _bill_page(request, found):
    """The page as it is now, whichever address opened it."""
    bill = selectors.bill_that_counts(request.business, request.branch, found)
    if bill:
        return _made_page(request, found, bill)
    if found.status not in TAKES_CHARGES:
        return to_the_booking(request, found)
    return _form_page(request, found, _form(request, found))


def _form(request, found, data=None):
    place = (request.business, request.branch)
    may_give_one = found.status == Status.BACK and request.user.has_perm(GIVE_DISCOUNT)
    return BillForm(
        data,
        charges=selectors.saved_charges(*place, found),
        before=selectors.last_cancelled(*place, found),
        # A page from before it was Back had no such box, and its charges are saved all the same.
        with_discount=may_give_one and (data is None or "discount" in data),
    )


def _draft(request, found, form):
    """The bill as it would be made now with what is typed, or None while a box is wrong."""
    if form.is_bound and not form.is_valid():
        return None
    return selectors.draft_of(request.business, request.branch, found, **form.typed())


def _form_context(request, found, form):
    place = (request.business, request.branch)
    draft = _draft(request, found, form)
    return {
        "form": form,
        "booking": found,
        "draft": draft,
        # The rent and what is gone stand on the page also while a box is wrong.
        "saved": draft or selectors.draft_of(*place, found),
        "so_far": draft
        and selectors.MoneySoFar(draft.sums, _paid(request, found), is_billed=False),
        "cancelled": selectors.cancelled_bills(*place, found),
        "address": _bill_address(request, found),
    }


def _paid(request, found):
    paid = selectors.paid_on_each(request.business, request.branch, [found])
    return paid.get(found.pk, Decimal(0))


def _form_page(request, found, form, *, part="", status=200):
    return render(request, f"{FORM_PAGE}{part}", _form_context(request, found, form), status=status)


def _show_the_sums(request, found, form):
    """What it adds up to while a person types. It only shows, so an old page gets its answer
    too."""
    return _form_page(request, found, form, part="#answer" if asks_for_a_part(request) else "")


def _refused(request, found, form):
    point_at_the_problem(form)
    part = "#bill_form" if asks_for_a_part(request) else ""
    return _form_page(request, found, form, part=part, status=422)


def _save(request, found, form):
    """Saves the extra charges, and makes no bill (BILL-4)."""
    typed = form.typed()
    try:
        saved, is_changed = services.save_charges(
            request.business, request.branch, found.pk, charges=typed["charges"]
        )
    except ValidationError as refused:
        refuse(form, refused)
        return _refused(request, found, form)
    if is_changed:
        messages.success(request, _("The charges are saved. The final bill is not made yet."))
    else:
        messages.info(request, _("No charge changed, so nothing was saved."))
    if any(typed[box] != form.initial[box] for box in ("discount", "round_to") if box in typed):
        said = _("The discount and the round-off are not kept. Type them when you make the bill.")
        messages.info(request, said)
    return _to_the_bill(request, saved)


def _ask(request, found, form):
    """Asks before the bill is made, with its total and what it does (BILL-8)."""
    if not request.user.has_perm(MAKE_BILL):
        raise PermissionDenied
    draft = _draft(request, found, form)
    if draft.discount_problem:
        form.add_error("discount", draft.discount_problem)
    if form.errors or draft.in_the_way:
        return _refused(request, found, form)
    answer = _question(request, found, form, draft, uuid.uuid7())
    # The form is sent to come back in its own place. This answer opens over the page.
    answer["HX-Retarget"], answer["HX-Reswap"] = "#box", "innerHTML"
    return answer


def _question(request, found, form, draft, new_key, status=200):
    make_address = reverse("bills:make_final_bill", args=[found.pk, new_key])
    context = {
        "form": form,
        "booking": found,
        "draft": draft,
        "so_far": selectors.MoneySoFar(draft.sums, _paid(request, found), is_billed=False),
        "moved": form.moved_under(draft.saved),
        "address": f"{make_address}{from_accounts(request)}",
        "back": _bill_address(request, found),
    }
    return render_box(request, "bills/make_box.html", context, status)


@page(MAKE_BILL)
@require_http_methods(["GET", "POST"])
def make_final_bill(request, key, new_key):
    """Makes the final bill, after its question (BILL-8). When anything moved since the person saw
    the total, the question comes back with the new one."""
    place = (request.business, request.branch)
    found = find_booking(*place, key)
    if request.method == "GET":
        return _bill_page(request, found)
    before = selectors.saved_bill(*place, found, new_key)
    if before is not None:
        return _made(request, found, before)
    form = _form(request, found, request.POST)
    if form.is_valid():
        try:
            made, _made_now = services.make_final_bill(
                *place,
                key,
                new_key,
                request.user,
                seen=request.POST.get("seen", ""),
                **form.typed(),
            )
        except ValidationError as refused:
            # Its boxes are not on this one.
            form.add_error(None, refused.messages)
        else:
            return _made(request, found, made)
    found = find_booking(*place, key)
    draft = _draft(request, found, _form(request, found, request.POST))
    if draft is None or found.status != Status.BACK:
        messages.warning(request, _("No bill was made. This is how it is now."))
        return _to_the_bill(request, found)
    return _question(request, found, form, draft, new_key, status=422)


def _made(request, found, bill):
    """The answer to a bill that was made now, or by the same tap sent before."""
    if bill.cancelled_at:
        # An old page brought back by Back.
        said = _("Nothing new was made: this form made the bill %(number)s, which was cancelled.")
        messages.warning(request, said % {"number": bill.number})
    else:
        messages.success(request, _("Final bill %(number)s is made.") % {"number": bill.number})
    return _to_the_bill(request, found)


def _to_the_bill(request, found):
    return whole_page_to(request, _bill_address(request, found))


def _bill_address(request, found):
    """The page of its final bill. One that was opened from Accounts says so all along: also through
    the box that makes or cancels the bill, so the payment after it leads back there (BILL-24)."""
    return f"{reverse('bills:final_bill', args=[found.pk])}{from_accounts(request)}"


# ---------------------------------------------------------------------------
# Once it is made


def _made_page(request, found, bill):
    place = (request.business, request.branch)
    shown = selectors.bill_paper(*place, bill)
    context = {
        "booking": found,
        "cancelled": selectors.cancelled_bills(*place, found),
        "payment_key": uuid.uuid7(),
        # Opened from Accounts, its boxes lead back there.
        "from_accounts": from_accounts(request),
        **_paper_context(shown),
    }
    return render(request, "bills/final_bill.html", context)


def _paper_context(shown):
    """What the paper of a bill shows, on its page and in its file (PAPER-1)."""
    return {
        "shown": shown,
        "details": shown.details,
        "file_name": shown.file_name,
        "paper": PAPER,
        "pdf_address": reverse("bills:bill_file", args=[shown.bill.pk]),
    }


@page(SEND_BILL)
@require_safe
def cancelled_bill(request, key):
    """A final bill that was cancelled, with its paper (PAPER-15). Somebody can still hold it, and
    ask about its number. One that counts has the page of its booking's final bill."""
    place = (request.business, request.branch)
    bill = selectors.find_bill(*place, key)
    if bill.cancelled_at is None:
        return _to_the_bill(request, bill.booking)
    context = {"booking": bill.booking, **_paper_context(selectors.bill_paper(*place, bill))}
    return render(request, "bills/cancelled_bill.html", context)


@page(SEND_BILL)
@require_safe
def bill_file(request, key):
    """The paper of a final bill as a file, also of a cancelled one."""
    place = (request.business, request.branch)
    context = _paper_context(selectors.bill_paper(*place, selectors.find_bill(*place, key)))
    return pdf_answer(request, PAPER, context, letterhead_files(context["details"]))


@page(CANCEL_BILL)
@require_http_methods(["GET", "POST"])
def cancel_final_bill(request, key):
    """Asks why, then cancels a final bill, so it can be made again (BILL-13)."""
    place = (request.business, request.branch)
    bill = selectors.find_bill(*place, key)
    if request.method == "GET" and bill.cancelled_at:
        return _to_the_bill(request, bill.booking)
    form = CancelBillForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        cancelled, done_now = services.cancel_final_bill(
            *place, key, request.user, **form.cleaned_data
        )
        if done_now:
            said = _("Final bill %(number)s is cancelled. Make a new one when it is right.")
            messages.success(request, said % {"number": cancelled.number})
        else:
            messages.info(request, _("It was cancelled already."))
        return _to_the_bill(request, bill.booking)
    point_at_the_problem(form)
    context = {
        "form": form,
        "bill": bill,
        "booking": bill.booking,
        "address": f"{request.path}{from_accounts(request)}",
        "back": _bill_address(request, bill.booking),
    }
    return render_box(request, "bills/cancel_bill_box.html", context, 422 if form.errors else 200)
