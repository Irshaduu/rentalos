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
from apps.bills.forms import CorrectForm, PaymentForm, day_opened
from apps.bookings.models import Status
from apps.bookings.selectors import find_booking
from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import render_box, whole_page_to
from apps.core.text import tidy
from apps.users.decorators import page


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
        # Cancelled meanwhile: its page says so.
        return _to_the_booking(request, found)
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
    context = {
        "form": form,
        "booking": found,
        "new_key": new_key,
        "today": today,
        "so_far": selectors.money_so_far(*place, found),
    }
    return _box(request, "bills/payment_box.html", context)


def _paid(request, found, saved):
    messages.success(request, _("Saved. %(paid)s.") % {"paid": _in_words(saved)})
    return _to_the_booking(request, found)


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
    return _to_the_booking(request, found)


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
    return _to_the_booking(request, found)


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
    return _to_the_booking(request, wrong.booking)


def _in_words(payments):
    """Like "Cash ₹2,000 and UPI ₹3,000"."""
    return get_text_list([str(payment) for payment in payments], _("and"))


def _to_the_booking(request, found):
    return whole_page_to(request, reverse("bookings:booking", args=[found.pk]))


def _box(request, template, context):
    form = context["form"]
    point_at_the_problem(form)
    return render_box(request, template, context, 422 if form.errors else 200)
