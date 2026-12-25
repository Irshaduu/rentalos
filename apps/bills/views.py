"""The boxes for the money of a booking (docs/SCREENS.md). Thin: from the request to a form, a
service and the answer (docs/ARCHITECTURE.md)."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from apps.bills import selectors, services
from apps.bills.forms import (
    Choice,
    CorrectForm,
    CorrectTakenForm,
    PaymentForm,
    WaitingMoneyForm,
    day_opened,
)
from apps.bills.models import Kind
from apps.bookings.models import Status
from apps.bookings.selectors import find_booking, never_booked
from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import render_box, whole_page_to
from apps.core.money import in_rupees
from apps.core.text import tidy
from apps.users.decorators import page

#: How a page that was opened from Accounts says so. Only this word is known, so no address can
#: lead anywhere else.
FROM_ACCOUNTS = "?from=accounts"


@page("bills.record_payment")
@require_http_methods(["GET", "POST"])
def add_payment(request, key, new_key):
    """Money received for a booking, in one way or in two (BILL-14, BILL-15)."""
    place = (request.business, request.branch)
    found = find_booking(*place, key)
    before = selectors.payments_of_form(*place, found, new_key)
    if before:
        return _paid_before(request, found, before)
    if request.method == "GET" and found.status == Status.CANCELLED:
        # Cancelled meanwhile.
        said = _("Booking %(number)s is cancelled, so it takes no payment.")
        if _was_never_booked(request, found):
            said = _("Estimate %(number)s is cancelled, so it takes no payment.")
        messages.info(request, said % {"number": found.number})
        return _leave(request, found)
    today = timezone.localdate()
    data = request.POST if request.method == "POST" else None
    form = PaymentForm(data, today=today, opened_on=day_opened(request.POST))
    if form.is_valid():
        try:
            saved, _saved_now = services.add_payment(
                *place,
                key,
                new_key,
                request.user,
                parts=form.parts(),
                paid_on=form.cleaned_data["paid_on"],
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _paid(request, found, saved)
    so_far = selectors.money_so_far(*place, found)
    context = {
        "form": form,
        "booking": found,
        "new_key": new_key,
        "today": today,
        "so_far": so_far,
        # Nothing is to pay once the date of an estimate has passed, so no amount is offered
        # (BILL-22).
        "whole": 0 if selectors.came_to_nothing(found, timezone.now()) else so_far.to_pay,
    }
    return _box(request, "bills/payment_box.html", context)


def _paid(request, found, saved):
    messages.success(request, _("Saved. %(paid)s.") % {"paid": _in_words(saved)})
    return _leave(request, found)


def _paid_before(request, found, before):
    """A form whose key is saved already. The same boxes are the same tap sent twice, and get the
    same answer. Anything else is an old page brought back by Back, which saved nothing."""
    if request.method == "POST":
        form = PaymentForm(request.POST, today=timezone.localdate())
        still_counts = not any(payment.corrected_at for payment in before)
        if still_counts and form.is_valid() and form.is_saved_as(before):
            return _paid(request, found, before)
        messages.warning(
            request,
            _(
                "Nothing new was saved: this form was used already. Press Add payment for another "
                "one."
            ),
        )
    return _leave(request, found)


@page("bills.correct_payment")
@require_http_methods(["GET", "POST"])
def correct_payment(request, key, new_key):
    """Marks a wrong payment, with why, and puts the right one beside it (BILL-19)."""
    place = (request.business, request.branch)
    wrong = selectors.find_payment(*place, key)
    if wrong.corrected_at:
        return _corrected_before(request, wrong, new_key)
    today = timezone.localdate()
    form = CorrectForm(
        request.POST if request.method == "POST" else None, payment=wrong, today=today
    )
    if form.is_valid():
        typed = form.cleaned_data
        try:
            right, _corrected_now = services.correct_payment(
                *place,
                key,
                new_key,
                request.user,
                why=typed["why"],
                note=typed["note"],
                parts=form.parts(),
                paid_on=typed.get("paid_on"),
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _corrected(request, wrong.booking, right)
    context = {"form": form, "payment": wrong, "booking": wrong.booking, "new_key": new_key}
    return _box(request, "bills/correct_box.html", context)


def _corrected(request, found, right):
    if right:
        said = _("Corrected. %(paid)s counts now.") % {"paid": _in_words(right)}
    else:
        said = _("Corrected. It counts no more, and is kept with why.")
    messages.success(request, said)
    return _leave(request, found)


def _corrected_before(request, wrong, new_key):
    """The same tap sent twice gets the same answer. Anything else is told who corrected it."""
    right = selectors.payments_of_form(
        request.business, request.branch, wrong.booking, wrong.corrected_key
    )
    still_counts = not any(payment.corrected_at for payment in right)
    if request.method == "POST" and wrong.corrected_key == new_key and still_counts:
        form = CorrectForm(request.POST, payment=wrong, today=timezone.localdate())
        if form.is_valid() and form.is_saved_as(right):
            before = (wrong.corrected_why, wrong.corrected_note)
            if (form.cleaned_data["why"], tidy(form.cleaned_data["note"])) == before:
                return _corrected(request, wrong.booking, right)
    messages.warning(
        request, _("Nothing was saved. %(why)s") % {"why": services.corrected_already(wrong)}
    )
    return _leave(request, wrong.booking)


# ---------------------------------------------------------------------------
# Money to give back


@page("bills.give_money_back")
@require_http_methods(["GET", "POST"])
def money_to_give_back(request, key, new_key):
    """What happens to money that waits, all of it or a part (BILL-21, BILL-22): it is given back,
    kept, or moved to another booking of the same customer."""
    place = (request.business, request.branch)
    found = find_booking(*place, key)
    before = selectors.payments_of_form(*place, found, new_key)
    if before:
        return _taken_before(request, found, before)
    now = timezone.now()
    waits = selectors.waits_on(*place, found, now)
    if request.method == "GET" and not waits:
        # Somebody else did it meanwhile. Accounts, where this can lead back to, would not say so.
        said = _("Nothing waits on booking %(number)s any more.")
        if _was_never_booked(request, found):
            said = _("Nothing waits on estimate %(number)s any more.")
        messages.info(request, said % {"number": found.number})
        return _leave(request, found)
    takes = selectors.bookings_that_take_money(*place, found, now)
    form = _waiting_form(request, found, waits, takes, opened_on=day_opened(request.POST))
    if form.is_valid():
        try:
            saved = _take(request, found, new_key, form.cleaned_data)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _taken(request, found, saved)
    context = {
        "form": form,
        "booking": found,
        "waits": waits,
        "takes": takes,
        "may_keep": selectors.can_be_kept(found),
        "was_never_booked": _was_never_booked(request, found),
        "today": form.today,
    }
    return _box(request, "bills/money_to_give_back_box.html", context)


def _waiting_form(request, found, waits, takes, *, opened_on=None):
    return WaitingMoneyForm(
        request.POST if request.method == "POST" else None,
        waits=waits,
        may_keep=selectors.can_be_kept(found),
        takes=takes,
        today=timezone.localdate(),
        opened_on=opened_on,
    )


def _take(request, found, new_key, typed):
    """Saves what was picked. Answers with the row that says what left this booking."""
    asked = (request.business, request.branch, found.pk, new_key, request.user)
    amount = typed["amount"]
    if typed["choice"] == Choice.KEEP:
        services.keep_money(*asked, amount=amount)
    elif typed["choice"] == Choice.MOVE:
        services.move_money(*asked, amount=amount, to_key=typed["to"])
    else:
        part = services.Part(typed["way"], amount, tidy(typed["reference"]))
        services.give_money_back(*asked, part=part, paid_on=typed["paid_on"])
    return selectors.payments_of_form(request.business, request.branch, found, new_key)


def _taken(request, found, saved):
    (row,) = saved
    amount = in_rupees(row.amount)
    if row.kind == Kind.KEPT:
        said = _("%(amount)s is kept, as a cancellation charge.") % {"amount": amount}
    elif row.kind == Kind.MOVED_OUT:
        said = _("%(amount)s is moved to booking %(number)s.")
        said %= {"amount": amount, "number": row.moved_with.number}
    else:
        said = _("%(amount)s is given back, %(way)s.")
        said %= {"amount": amount, "way": row.get_way_display()}
    if waits := selectors.waits_on(request.business, request.branch, found, timezone.now()):
        still = _("%(amount)s still waits.") % {"amount": in_rupees(waits)}
        said = f"{said} {still}"
    messages.success(request, said)
    return _leave(request, found)


def _taken_before(request, found, before):
    """A form whose key is saved already, as in _paid_before()."""
    if request.method == "POST":
        takes = [selectors.TakesMoney(one.moved_with, None) for one in before if one.moved_with]
        form = _waiting_form(request, found, 0, takes)
        still_counts = not any(one.corrected_at for one in before)
        if still_counts and form.is_valid() and form.is_saved_as(before):
            return _taken(request, found, before)
        messages.warning(
            request, _("Nothing new was saved: this form was used already. Open it once more.")
        )
    return _leave(request, found)


@page("bills.correct_payment")
@require_http_methods(["GET", "POST"])
def correct_taken(request, key, new_key):
    """Marks money that was given back, kept or moved as wrong, with why. It is on its booking
    again then, and mostly waits there (BILL-26)."""
    place = (request.business, request.branch)
    wrong = selectors.find_taken(*place, key)
    found = wrong.booking
    form = CorrectTakenForm(request.POST if request.method == "POST" else None, kind=wrong.kind)
    if wrong.corrected_at:
        return _taken_corrected_before(request, wrong, new_key, form)
    if form.is_valid():
        try:
            services.correct_taken(*place, key, new_key, request.user, **form.cleaned_data)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _taken_corrected(request, found)
    context = {
        "form": form,
        "payment": selectors.with_the_other_booking(*place, wrong),
        "booking": found,
        "was_never_booked": _was_never_booked(request, found),
        "waits_again": selectors.waits_on(*place, found, timezone.now(), back=wrong.amount),
    }
    return _box(request, "bills/correct_taken_box.html", context)


def _taken_corrected(request, found):
    messages.success(request, _("Corrected. It counts no more, and is kept with why."))
    return _leave(request, found)


def _taken_corrected_before(request, wrong, new_key, form):
    """As in _corrected_before(): the same tap sent twice, or somebody who comes too late."""
    if wrong.corrected_key == new_key and form.is_valid():
        typed = (form.cleaned_data["why"], tidy(form.cleaned_data["note"]))
        if typed == (wrong.corrected_why, wrong.corrected_note):
            return _taken_corrected(request, wrong.booking)
    said = _("Nothing was saved. %(why)s") % {"why": services.corrected_already(wrong)}
    messages.warning(request, said)
    return _leave(request, wrong.booking)


def _was_never_booked(request, found):
    """Whether a box and a notice call it an estimate, as its own page does (BOOK-22)."""
    return found.pk in never_booked(request.business, request.branch, [found])


def _in_words(payments):
    """Like "Cash ₹2,000 and UPI ₹3,000"."""
    return get_text_list([str(payment) for payment in payments], _("and"))


def from_accounts(request):
    """What the addresses of this page carry on when it was opened from Accounts."""
    return FROM_ACCOUNTS if request.GET.get("from") == "accounts" else ""


def _back(request, found):
    """The page that a box leads back to: Accounts when it was opened from there, or the booking."""
    if from_accounts(request) and request.user.has_perm("bills.see_accounts"):
        return reverse("bills:accounts")
    return reverse("bookings:booking", args=[found.pk])


def _leave(request, found):
    return whole_page_to(request, _back(request, found))


def _box(request, template, context):
    form = context["form"]
    point_at_the_problem(form)
    context |= {
        "address": f"{request.path}{from_accounts(request)}",
        "back": _back(request, context["booking"]),
    }
    return render_box(request, template, context, 422 if form.errors else 200)
