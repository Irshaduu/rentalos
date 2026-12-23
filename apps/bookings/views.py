"""The pages of the customers: the list, one customer, and the box that adds or changes one. Thin:
from the request to a form, a service and the answer (docs/ARCHITECTURE.md).

They are here and not in `customers`, because they show bookings too, once those are built.
"""

import uuid
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_safe

from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import asks_for_a_part, render_box, whole_page_to
from apps.core.text import tidy
from apps.customers import selectors, services
from apps.customers.forms import CustomerForm, EditCustomerForm
from apps.users.decorators import page


@page("customers.see_customers")
@require_safe
def customers(request):
    """Every customer, by name. Its address keeps the search. An ask from inside the page, like the
    search as it is typed, gets only what changes."""
    listed = selectors.customer_list(request.business, search=request.GET.get("q", ""))
    context = {"listed": listed, "new_key": uuid.uuid7()}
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
    found = selectors.find_customer(request.business, key)
    return render(request, "bookings/customer.html", {"customer": found})


@page("customers.save_customer")
@require_http_methods(["GET", "POST"])
def new_customer(request, key):
    """Adds a customer, and goes on to their page."""
    saved = selectors.saved_customer(request.business, key)
    if saved is not None:
        return _added_before(request, saved)
    form = CustomerForm(request.POST if request.method == "POST" else None)
    who_has_it = None
    if request.method == "POST" and form.is_valid():
        try:
            added, _now = services.add_customer(request.business, key, **form.cleaned_data)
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
    saved = selectors.find_customer(request.business, key)
    form = EditCustomerForm(request.POST if request.method == "POST" else None, customer=saved)
    who_has_it = None
    if request.method == "POST" and form.is_valid():
        changes = form.changes()
        try:
            changed = services.edit_customer(request.business, key, changes=changes)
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
