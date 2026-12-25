"""The pages of stock: the list, an item's box, adding and changing an item, its photo, and changing
its count. Thin: from the request to a form, a service and the answer (docs/ARCHITECTURE.md).

A box is opened over the page it came from, and works as a page of its own too. What is saved in
an item's box is answered there, with the item as it is now, so the person keeps their place.
"""

import uuid
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_safe

from apps.core.days import day_named
from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import asks_for_a_part, render_box, whole_page_to
from apps.core.money import in_rupees
from apps.core.pieces import PiecesFormField
from apps.core.text import tidy
from apps.stock import selectors, services
from apps.stock.forms import CountForm, EditItemForm, NewItemForm, PhotoForm
from apps.stock.models import Category
from apps.users.decorators import kept_by_the_browser, page

SEE_PURCHASE_PRICE = "stock.see_purchase_price"
SET_PURCHASE_PRICE = "stock.set_purchase_price"

#: The boxes of an item, with the permission to change each on a saved item.
ITEM_BOXES = {
    "name": "stock.edit_item",
    "category": "stock.edit_item",
    "rent": "stock.set_rent",
    "purchase_price": SET_PURCHASE_PRICE,
}

#: The category picked already on a new item, when the list shows them all: most items are one.
USUAL_CATEGORY = "Serving Vessels"

#: htmx tells the page under the box, and a list of items there asks for itself again (stock.html).
STOCK_CHANGED = '{"stock-changed": {"target": "body"}}'


# ---------------------------------------------------------------------------
# The list


@page("stock.see_stock")
@require_safe
def stock(request):
    """Every item under its category. Its address keeps the search and the category. An ask from
    inside the page, like the search as it is typed, gets only what changes."""
    listed = selectors.stock_list(
        request.business,
        request.branch,
        search=request.GET.get("q", ""),
        category=request.GET.get("category", ""),
        with_prices=request.user.has_perm(SEE_PURCHASE_PRICE),
    )
    picked = str(listed.picked.pk) if listed.picked else ""
    context = {
        "stock": listed,
        "picked": picked,
        "chips": [
            {
                "name": chip.category.name if chip.category else _("All"),
                "address": _list_address(listed.search, chip.key),
                "count": chip.count,
                "lit": chip.lit,
            }
            for chip in listed.chips
        ],
        "in_all": _list_address(listed.search),
        "cleared": _list_address(category=picked),
        "new_key": uuid.uuid7(),
    }
    if asks_for_a_part(request):
        answer = render(request, "stock/stock.html#list_answer", context)
        answer["HX-Replace-Url"] = _list_address(listed.search, picked)
        return answer
    return render(request, "stock/stock.html", context | _just_added(request, listed))


#: Marks the word that an item was added, which stands over its row.
AT_ITS_ROW = "at-its-row"


def _just_added(request, listed):
    """The key of the item that was just added, when its row is on the page, and what is said over
    that row. Every other word stands at the top, as on any page."""
    added = request.GET.get("added", "")
    if added not in {str(row.item.pk) for shelf in listed.shelves for row in shelf.rows}:
        return {"added": ""}
    said = list(messages.get_messages(request))
    return {
        "added": added,
        "said_at_its_row": [one for one in said if one.extra_tags == AT_ITS_ROW],
        "messages": [one for one in said if one.extra_tags != AT_ITS_ROW],
    }


def _list_address(search="", category=""):
    asked = {"q": search, "category": category}
    query = urlencode({key: value for key, value in asked.items() if value})
    return reverse("stock:stock") + (f"?{query}" if query else "")


# ---------------------------------------------------------------------------
# One item


@page("stock.see_stock")
@require_safe
def item(request, key):
    return _item_box(request, key)


def _item_box(request, key, photo_form=None):
    """The item's box on the day its address names, or today. `photo_form` is a refused photo."""
    now = timezone.now()
    box = selectors.item_box(
        request.business,
        request.branch,
        key,
        now=now,
        day=_day_asked(request),
        with_prices=request.user.has_perm(SEE_PURCHASE_PRICE),
    )
    context = {
        "box": box,
        "today": timezone.localdate(now),
        "count_key": uuid.uuid7(),
        "photo_form": photo_form or PhotoForm(),
        "at_day": _at_day(request),
    }
    return render_box(request, "stock/item_box.html", context, 422 if photo_form else 200)


def _day_asked(request):
    """The day in the address, or None."""
    return day_named(request.GET.get("day", ""))


def _at_day(request):
    """The day in the address, for the boxes that open from the item's box and lead back to it. The
    item's box shows the nearest day when it is none that can be picked."""
    day = _day_asked(request)
    return f"?day={day.isoformat()}" if day else ""


def _back_to_the_item(request, key):
    """The item again after a save in its box, in the same place. A page of its own goes on to the
    item's page."""
    if not asks_for_a_part(request):
        return redirect(reverse("stock:item", args=[key]) + _at_day(request))
    answer = _item_box(request, key)
    answer["HX-Trigger"] = STOCK_CHANGED
    return answer


# ---------------------------------------------------------------------------
# An item's photo


@page("stock.see_stock")
@kept_by_the_browser
@require_safe
def photo(request, key, size):
    """One size of a photo, by the photo's own key (STOCK-18)."""
    return HttpResponse(
        selectors.photo_bytes(request.business, key, size), content_type="image/jpeg"
    )


@page("stock.edit_item")
@require_http_methods(["GET", "POST"])
def set_photo(request, key):
    """Gives an item its photo, from the item's box (ROLE-14). Opened by its address, it is that
    box."""
    if request.method == "GET":
        return _item_box(request, key)
    form = PhotoForm(request.POST, request.FILES)
    if form.is_valid():
        services.set_photo(request.business, key, form.cleaned_data["photo"])
        messages.success(request, _("Photo saved. It shows in the stock list."))
        return _back_to_the_item(request, key)
    point_at_the_problem(form)
    return _item_box(request, key, form)


# ---------------------------------------------------------------------------
# Adding and changing an item


@page("stock.new_item")
@require_http_methods(["GET", "POST"])
def new_item(request, key):
    """Adds an item. While its name is typed, the page asks this address for the items with nearly
    the same name (STOCK-3)."""
    # Before the key: the last ask can come after its form is saved, and must move nothing.
    if request.method == "GET" and asks_for_a_part(request) and "name" in request.GET:
        similar = selectors.similar_items(request.business, request.GET["name"])
        return render(request, "stock/new_item_box.html#similar", {"similar": similar})
    saved = selectors.saved_item(request.business, key)
    if saved is not None:
        return _added_before(request, saved)
    if request.method == "GET":
        opened_with = {
            "name": request.GET.get("name", ""),
            "category": request.GET.get("category") or _usual_category(request.business),
        }
        return _new_item_box(request, key, _new_item_form(request, initial=opened_with))
    form = _new_item_form(request, request.POST, request.FILES)
    if form.is_valid():
        try:
            added, _now = services.add_item(
                request.business, request.branch, key, request.user, **form.cleaned_data
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _added(request, added)
    point_at_the_problem(form)
    return _new_item_box(request, key, form)


def _new_item_form(request, data=None, files=None, **more):
    allowed = request.user.has_perm(SET_PURCHASE_PRICE)
    return NewItemForm(data, files, business=request.business, with_purchase_price=allowed, **more)


def _new_item_box(request, key, form):
    similar = selectors.similar_items(request.business, form["name"].value() or "")
    context = {"form": form, "key": key, "similar": similar}
    return render_box(request, "stock/new_item_box.html", context, 422 if form.errors else 200)


def _usual_category(business):
    return Category.objects.for_business(business).filter(name=USUAL_CATEGORY).first()


def _added(request, added):
    """The list at its new row, or an empty form for the next item."""
    if request.POST.get("then") != "next":
        said = _("Saved. %(name)s is in the stock list.") % {"name": added.name}
        messages.success(request, said, extra_tags=AT_ITS_ROW)
        # The key in the address too, because a new place on the same page loads nothing.
        place = f"?added={added.pk}#item-{added.pk}"
        return whole_page_to(request, reverse("stock:stock") + place)
    messages.success(
        request,
        _("Saved. %(name)s is in the stock list. Now the next one.") % {"name": added.name},
    )
    key = uuid.uuid7()
    if not asks_for_a_part(request):
        address = reverse("stock:new_item", args=[key])
        return redirect(f"{address}?category={added.category_id}")
    form = _new_item_form(request, initial={"category": added.category_id})
    form.fields["name"].widget.attrs["autofocus"] = True
    answer = _new_item_box(request, key, form)
    answer["HX-Trigger"] = STOCK_CHANGED
    return answer


def _added_before(request, saved):
    """A form whose key is saved already. The same boxes are the same tap sent twice, and get the
    same answer. Anything else is an old page brought back by Back, which saved nothing."""
    if request.method == "POST":
        form = _new_item_form(request, request.POST, request.FILES)
        if form.is_valid() and _is_this_item(request, form.cleaned_data, saved):
            return _added(request, saved)
        messages.warning(
            request,
            _(
                "Nothing new was saved: this form already added %(name)s. Press Add item for the "
                "next one."
            )
            % {"name": saved.name},
        )
    return whole_page_to(request, reverse("stock:stock"))


def _is_this_item(request, typed, saved):
    first = selectors.first_count(request.business, request.branch, saved)
    boxes = {name: value for name, value in typed.items() if name != "photo"}
    return (
        boxes | {"name": tidy(boxes["name"])}
        == {name: first if name == "pieces" else getattr(saved, name) for name in boxes}
    ) and _is_its_photo(request, typed["photo"], saved)


def _is_its_photo(request, sent, saved):
    """Whether this is the photo the item has. The same file always makes the same bytes."""
    if sent is None or saved.photo_key is None:
        return sent is None and saved.photo_key is None
    _small, big = services.photo_sizes(sent)
    return selectors.photo_bytes(request.business, saved.photo_key, "big") == big


@page("stock.see_stock")
@require_http_methods(["GET", "POST"])
def edit_item(request, key):
    """Changes an item. Each role gets only the boxes it may change (ROLE-14 to ROLE-16)."""
    boxes = {name for name, needed in ITEM_BOXES.items() if request.user.has_perm(needed)}
    if not boxes:
        raise PermissionDenied
    saved = selectors.find_item(
        request.business, key, with_prices=request.user.has_perm(SET_PURCHASE_PRICE)
    )
    form = EditItemForm(request.POST if request.method == "POST" else None, item=saved, boxes=boxes)
    if request.method == "POST" and form.is_valid():
        changes = form.changes()
        try:
            changed = services.edit_item(request.business, key, request.user, changes=changes)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            _say_what_changed(request, changed, changes)
            return _back_to_the_item(request, key)
    point_at_the_problem(form)
    context = {"form": form, "item": saved, "at_day": _at_day(request)}
    return render_box(request, "stock/edit_item_box.html", context, 422 if form.errors else 200)


def _say_what_changed(request, changed, changes):
    if not changes:
        messages.info(request, _("Nothing changed, so nothing was saved."))
    elif "rent" in changes:
        messages.success(
            request,
            _("Saved. New estimates use %(rent)s a piece.") % {"rent": in_rupees(changed.rent)},
        )
    else:
        messages.success(request, _("Saved. %(name)s is changed.") % {"name": changed.name})


# ---------------------------------------------------------------------------
# Changing the count


@page("stock.count_pieces")
@require_http_methods(["GET", "POST"])
def count(request, key, new_key):
    """Adds pieces to an item, or takes them out, with why (STOCK-7).

    While a number is typed, the page asks this address what the change would do. A booking it
    leaves short is named in red before anything is saved (STOCK-10): a send that did not show it
    yet, like a quick tap on a weak signal, comes back with it and saves nothing. `warned` is the
    number of pieces the page showed it for.
    """
    changed = selectors.find_item(request.business, key)
    # Before the key, as in new_item().
    if request.method == "GET" and asks_for_a_part(request) and "way" in request.GET:
        look = _look(request, changed, request.GET)
        return render(request, "stock/count_box.html#look_answer", look)
    before = selectors.saved_count_change(request.business, request.branch, changed, new_key)
    if before is not None:
        return _counted_before(request, changed, before)
    if request.method == "GET":
        return _count_box(
            request, changed, new_key, CountForm(), _look(request, changed, request.GET)
        )

    form = CountForm(request.POST)
    if form.is_valid():
        typed = form.cleaned_data
        try:
            services.change_count(
                request.business,
                request.branch,
                new_key,
                request.user,
                item=changed,
                pieces=typed["pieces"],
                why=typed["why"],
                note=typed["note"],
                warned=request.POST.get("warned") == str(typed["pieces"]),
            )
        except services.LeavesShort as stopped:
            look = {"look": stopped.look, "taking": True, "pieces": typed["pieces"]}
            return _count_box(request, changed, new_key, form, {**look, "stopped": True})
        except ValidationError as refused:
            refuse(form, refused)
        else:
            return _counted(request, changed)
    point_at_the_problem(form)
    return _count_box(request, changed, new_key, form, _look(request, changed, request.POST))


def _look(request, changed, data):
    """What the page shows about the pieces typed so far. What is no count yet counts as none: its
    own box says so when it is sent."""
    taking = data.get("way") == CountForm.OUT
    try:
        pieces = PiecesFormField(allow_zero=True).clean(data.get("pieces", ""))
    except ValidationError:
        pieces = 0
    look = selectors.look_at_count(
        request.business,
        request.branch,
        changed,
        pieces=pieces,
        taking=taking,
        now=timezone.now(),
    )
    return {"look": look, "taking": taking, "pieces": pieces}


def _count_box(request, changed, new_key, form, look):
    context = {
        "form": form,
        "item": changed,
        "new_key": new_key,
        "at_day": _at_day(request),
        **look,
    }
    status = 422 if form.errors or look.get("stopped") else 200
    return render_box(request, "stock/count_box.html", context, status)


def _counted(request, changed):
    owned = selectors.pieces_owned(request.business, request.branch, [changed])[changed.pk]
    said = ngettext(
        "Saved. %(name)s: %(pieces)s piece in stock now.",
        "Saved. %(name)s: %(pieces)s pieces in stock now.",
        owned,
    )
    messages.success(request, said % {"name": changed.name, "pieces": floatformat(owned, "0g")})
    return _back_to_the_item(request, changed.pk)


def _counted_before(request, changed, before):
    """A form whose key is saved already, as in _added_before()."""
    if request.method == "POST":
        form = CountForm(request.POST)
        if form.is_valid() and _is_this_change(form.cleaned_data, before):
            return _counted(request, changed)
        messages.warning(
            request,
            _(
                "Nothing new was saved: this form was used already. Press Change the count for a "
                "new change."
            ),
        )
    return _back_to_the_item(request, changed.pk)


def _is_this_change(typed, before):
    return (typed["pieces"], typed["why"], tidy(typed["note"])) == (
        abs(before.pieces),
        before.why,
        before.note,
    )
