"""What a person has typed on New estimate or Edit, between two sends of the page.

Nothing is kept on the server until it is saved. Each send of the page holds every box, and this
reads them, does the one thing that was asked, like an item added, and gives back what the page
shows next. So the page works in the same way with no script, and a refused form keeps everything.

Once a booking is Out the form is shorter: only what can still change has a box (BOOK-15). Each page
says which form it is (`opened_as`), and is read as that one, whatever the booking became meanwhile.
The save then refuses what cannot change any more, and the form comes back as the one of now.

The rules: docs/rules/bookings.md, BOOK-3 to BOOK-19. No count is worked out here: how the items
stand comes from look_at_items(), which counts as the check of a save does (BOOK-8).
"""

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bookings import selectors, services
from apps.bookings.forms import BookingForm, BorrowedForm, LineForm, VenueForm
from apps.bookings.models import BookingLine, BorrowedItem, Status, What
from apps.bookings.services import MOST_BORROWED, MOST_ITEMS, Edit
from apps.bookings.times import usual_times, with_moved_times
from apps.core.forms import point_at_the_problem, refuse
from apps.core.phones import is_digits
from apps.core.text import tidy
from apps.customers import selectors as customer_selectors
from apps.customers.forms import CustomerForm
from apps.customers.services import add_customer
from apps.stock import selectors as stock_selectors
from apps.stock.models import Item

#: The usual events, one tap each. Any other is typed.
USUAL_EVENTS = (
    gettext_lazy("Wedding"),
    gettext_lazy("Reception"),
    gettext_lazy("Nikah"),
    gettext_lazy("Engagement"),
    gettext_lazy("Birthday party"),
    gettext_lazy("Housewarming"),
)

TIMES = (What.LOADING, What.SETUP, What.BACK)
#: The days and times that move together (BOOK-4).
MOVING = (What.FIRST_DAY, What.LAST_DAY, *TIMES)
#: Every box that says something about them.
TIME_BOXES = (*MOVING, *(f"shown-{name}" for name in MOVING), "by_hand")

#: How many customers, venues or items show at once to pick from.
SHOWN = 6

#: The start of the names of the boxes that add a customer or a venue in place.
NEW_CUSTOMER, NEW_VENUE = "new_customer", "new_venue"
#: The hidden boxes with the keys that those two are saved under.
CUSTOMER_KEY, VENUE_KEY = "customer_key", "venue_key"

LINE = re.compile(r"line-(?P<key>[0-9a-f-]{36})-pieces")
BORROWED = re.compile(r"borrowed-(?P<key>[0-9a-f-]{36})-(?:pieces|cost)")
#: Any box of an item or of a borrowed item.
ROW_BOX = re.compile(r"(?P<row>(?:line|borrowed)-[0-9a-f-]{36})-[a-z]+")
#: The key in the name of any box of a borrowed item.
BORROWED_KEY = re.compile(r"(?<=^borrowed-)[0-9a-f-]{36}")


@dataclass(frozen=True)
class Found:
    """What a search in the form found: the first few, and how many more match."""

    rows: list
    more: int = 0

    @classmethod
    def first_of(cls, every):
        return cls(every[:SHOWN], max(len(every) - SHOWN, 0))


@dataclass
class TypedLine:
    """One item on the form, with its box for pieces."""

    item: Item
    form: LineForm
    #: The rent of its saved line, or of the item today (BOOK-7).
    rent: Decimal
    #: How many of its pieces have left the godown.
    pieces_out: int = 0
    #: How the item stands over the trip. None while the trip is not known.
    standing: selectors.LineLook | None = None

    @property
    def key(self):
        return self.item.pk

    @property
    def pieces(self):
        return self.form.cleaned_data.get("pieces") or 0

    @property
    def is_taken_off(self):
        return not self.pieces_out and not self.form.cleaned_data.get("pieces", True)

    @property
    def amount(self):
        return self.pieces * self.rent


@dataclass
class TypedBorrowed:
    """One borrowed item on the form."""

    key: uuid.UUID
    form: BorrowedForm
    #: As it is saved. None for one that was added on this page, or that somebody took off.
    saved: BorrowedItem | None = None

    @property
    def pieces(self):
        if self.form.only_cost:
            return self.saved.pieces
        return self.form.cleaned_data.get("pieces") or 0

    @property
    def is_taken_off(self):
        return self.form.is_taken_off

    @property
    def amount(self):
        if self.form.only_cost:
            return self.saved.amount
        return self.pieces * (self.form.cleaned_data.get("rent") or 0)


class TypedBooking:
    """The form as it stands: its boxes, what they mean, and what is still in the way."""

    def __init__(self, business, branch, data, *, now, booking=None):
        """`data` is every box as the page sent it. `booking` is the saved one, on Edit."""
        self.business, self.branch, self.now = business, branch, now
        self.booking = booking
        self.data = dict(data)
        if booking is None:
            self.data["opened_as"] = Status.ESTIMATE
        elif self.data.get("opened_as") not in Status.values:
            self.data["opened_as"] = booking.status
        #: As the page sent them, before the times move below.
        self._times_sent = {name: self.data[name] for name in TIME_BOXES if name in self.data}
        #: The parts of the page that changed by more than their numbers: who, venue, times and
        #: items. And the rows that are new, or whose own box changed.
        self.parts = set()
        self.new_rows, self.changed_rows = set(), set()
        self.is_saving = False
        #: Whether the times had to change since the page showed them: because the event moved, or
        #: because the filled-in loading time has passed meanwhile (BOOK-24).
        self.times_moved = self.loading_passed = False
        #: What this form made already, when something else is typed in it now.
        self.made_before = None
        #: Who has a typed phone number already (CUST-2), and the venue that is saved already.
        self.phone_holder = self.venue_there = None
        self.home_left_out = False
        self.items_problem = ""
        #: The names of what was typed, and cannot change any more since this page was opened.
        self.not_kept = []
        self._refused_part = {}
        # The part that a button opened now.
        self._opened_part = ""
        self._read()

    # -----------------------------------------------------------------------
    # The page as it opens

    @classmethod
    def new(cls, business, branch, *, now, customer=None, day=None, copied=None):
        """An empty form, or one that opens with a customer, a day, or a copy of an earlier one
        (BOOK-10)."""
        copied = copied or {}
        customer = copied.get("customer", customer)
        opened_with = {"customer": customer and customer.pk, "first_day": day}
        may_change = services.MAY_CHANGE[Status.ESTIMATE]
        form = _unbound(
            business, customer, now, is_new=True, may_change=may_change, initial=opened_with
        )
        data = _boxes_of(form)
        for item, pieces in copied.get("pieces", {}).items():
            data |= _line_boxes(item, pieces)
        for boxes in copied.get("borrowed", []):
            data |= _new_borrowed_boxes(uuid.uuid7(), boxes)
        return cls(business, branch, data, now=now)

    @classmethod
    def saved(cls, business, branch, booking, *, now):
        """The form of a saved estimate or booking, as it is now."""
        opened_with = {name: getattr(booking, name) for name in BookingForm.base_fields} | {
            "customer": booking.customer_id,
            "venue": booking.venue_id,
            # An empty box says none.
            "service_staff": booking.service_staff or None,
        }
        may_change = services.MAY_CHANGE[booking.status]
        form = _unbound(
            business,
            booking.customer,
            now,
            is_new=False,
            may_change=may_change,
            initial=opened_with,
        )
        lines = selectors.lines_of(business, branch, [booking])
        borrowed = selectors.borrowed_of(business, branch, booking)
        data = _boxes_of(form) | {
            "opened_as": booking.status,
            "left_mark": selectors.mark_of_what_left([*lines, *borrowed]),
        }
        if What.VENUE in may_change:
            data["venue_q"] = str(booking.venue or "")
        data |= {f"shown-{name}": data[name] for name in MOVING if name in data}
        for line in lines if booking.status in services.TAKES_PIECES else []:
            data |= _line_boxes(line.item_id, line.pieces)
        for one in borrowed:
            data |= _saved_borrowed_boxes(one, booking)
        return cls(business, branch, data, now=now, booking=booking)

    @property
    def is_new(self):
        return self.booking is None

    @property
    def status(self):
        """Which form this is: what the booking was when the page opened."""
        return self.data["opened_as"]

    @property
    def may_change(self):
        """The event's details that have a box (BOOK-15)."""
        return services.MAY_CHANGE[self.status]

    @property
    def has_left(self):
        """Whether this is the shorter form, of a booking that is Out or after."""
        return self.status not in (Status.ESTIMATE, Status.BOOKED)

    @property
    def takes_pieces(self):
        return self.status in services.TAKES_PIECES

    # -----------------------------------------------------------------------
    # Reading the boxes

    def _read(self):
        """Makes the forms from the boxes, again after each change of a box."""
        if self.has_left:
            self.customer = self._homes_of = self.booking.customer
        else:
            self.customer = self._customer_named("customer")
            # While another customer is looked for, the venue stays: it can be the home of the same
            # one.
            self._homes_of = self.customer or self._customer_named("customer_before")
        self.form = self._booking_form()
        if moved := self._moved_times():
            self.times_moved = True
            self.parts.add("times")
            self.data |= moved
            self.form = self._booking_form()
        self._keep_what_shows()
        self.venue = self.booking.venue if self.has_left else self._venue_picked()
        self.lines = self._read_lines() if self.takes_pieces else []
        self.borrowed = self._read_borrowed()
        for row in [*self.lines, *self.borrowed]:
            if row.key in self.new_rows:
                _ask_first(row.form)
        self.new_customer = self._part_form(CustomerForm, NEW_CUSTOMER)
        self.new_venue = self._part_form(VenueForm, NEW_VENUE)
        self._look()

    def _customer_named(self, box):
        key = key_of(self.data.get(box))
        customers = customer_selectors.customers_of(self.business)
        return customers.filter(pk=key).first() if key else None

    def _booking_form(self):
        form = BookingForm(
            self.data,
            business=self.business,
            customer=self._homes_of,
            today=timezone.localdate(self.now),
            is_new=self.is_new,
            may_change=self.may_change,
        )
        return self._quietly(form)

    def _quietly(self, form):
        """The form, read. While a person still types, nothing is said to be wrong."""
        form.full_clean()
        if not self.is_saving:
            form.errors.clear()
        return form

    def _venue_picked(self):
        """The venue that is picked. When something else was typed over its name it is picked no
        more, and with an empty box there is none."""
        venue = self.form.cleaned_data.get("venue")
        typed = tidy(self.data.get("venue_q", ""))
        if venue is not None and typed != str(venue):
            venue = None
            self.data["venue"] = ""
            self.form = self._booking_form()
        if typed and venue is None and self.is_saving and "venue" not in self.form.errors:
            self.form.add_error("venue", _("Pick the venue from the list, or add it."))
        return venue

    def _read_lines(self):
        keys = _keys_in(self.data, LINE)
        items = stock_selectors.items_by_key(self.business, keys)
        rents = {}
        #: Of every saved line, also one that somebody else added since this page was opened.
        self._pieces_out = {}
        if self.booking:
            lines = selectors.lines_of(self.business, self.branch, [self.booking])
            rents = {line.item_id: line.rent for line in lines}
            self._pieces_out = {line.item_id: line.pieces_out for line in lines}

        def form_of(key):
            # A page from before the load left does not know of it: there the save says it, and the
            # form comes back with what has left.
            least = self._pieces_out.get(key, 0) if self.has_left else 0
            return LineForm(self.data, prefix=f"line-{key}", item=items[key], pieces_out=least)

        # In the order of the page, where a new one stands last in its category.
        return [
            TypedLine(
                items[key],
                self._quietly(form_of(key)),
                rents.get(key, items[key].rent),
                self._pieces_out.get(key, 0),
            )
            for key in keys
            if key in items
        ]

    def _read_borrowed(self):
        keys = _keys_in(self.data, BORROWED)
        ever = []
        if self.booking and keys:
            ever = selectors.ever_borrowed_of(self.business, self.branch, self.booking)
        # One that somebody took off meanwhile is still a saved one: what this person changed of it
        # is compared with what the page opened with (BOOK-16).
        was_saved = {one.pk for one in ever}
        saved = {one.pk: one for one in ever if one.pieces}
        rows = [
            TypedBorrowed(key, self._borrowed_form(key, key in was_saved), saved.get(key))
            for key in keys
        ]
        # One with only its cost shows the rest as it is saved, so it must be there.
        return [row for row in rows if row.saved or not row.form.only_cost]

    def _borrowed_form(self, key, was_saved):
        prefix = f"borrowed-{key}"
        form = BorrowedForm(
            self.data,
            prefix=prefix,
            is_new=not was_saved or f"initial-{prefix}-cost" not in self.data,
            only_cost=f"{prefix}-pieces" not in self.data,
        )
        return self._quietly(form)

    def _part_form(self, form_class, prefix):
        """The boxes that add a customer or a venue in place, while they stand open."""
        if prefix in self._refused_part:
            return self._refused_part[prefix]
        if prefix not in self._open_parts():
            return None
        form = form_class(self.data, prefix=prefix)
        form.errors.clear()
        if prefix == self._opened_part:
            _ask_first(form)
        return form

    def _look(self):
        """How each item stands over the trip, those that the search found too (BOOK-8)."""
        self.found_items, self.found_on_it = Found([]), []
        if not self.takes_pieces:
            return
        on_it = {line.item.pk for line in self.lines if line.pieces or line.pieces_out}
        matches = stock_selectors.items_to_pick(self.business, self.data.get("item_q", ""))
        found = Found.first_of([item for item in matches if item.pk not in on_it])
        #: So a search for an item of the form never says that nothing matches.
        self.found_on_it = [item for item in matches if item.pk in on_it]
        needed = dict.fromkeys(found.rows, 0) | {line.item: line.pieces for line in self.lines}
        looks = {}
        typed = self.form.cleaned_data
        loading_at = self.booking.loading_at if self.has_left else typed.get("loading_at")
        back_at = typed.get("back_at")
        if needed and loading_at and back_at and loading_at < back_at:
            looks = selectors.look_at_items(
                self.business,
                self.branch,
                needed,
                loading_at=loading_at,
                back_at=back_at,
                now=self.now,
                booking=self.booking,
                already_out=self._pieces_out,
            )
        for line in self.lines:
            look = looks.get(line.item.pk)
            line.standing = look and selectors.LineLook(line, look)
        self.found_items = Found([(item, looks.get(item.pk)) for item in found.rows], found.more)

    # -----------------------------------------------------------------------
    # The times (BOOK-4, BOOK-24)

    def _keep_what_shows(self):
        """Keeps the days and times that the page shows now, so the next send says what the person
        changed. While the event's date is half typed, the last good ones stay."""
        good = self.form.cleaned_data
        for name in MOVING:
            if good.get("first_day") and good.get(name):
                self.data[f"shown-{name}"] = self.data[name]

    def _moved_times(self):
        """The boxes of the days and times that must change, because the event moved, or because a
        filled-in loading time has passed by now. The page shows them before anything is saved."""
        if self.has_left:
            return {}
        typed = {name: self.form.cleaned_data.get(name) for name in MOVING}
        if typed["first_day"] is None:
            return {}
        shown = {name: self._box_shown(name) for name in MOVING}
        by_hand = {name: value for name, value in typed.items() if value and value != shown[name]}
        the_event_moved = by_hand.keys() & {"first_day", "last_day"}
        if self.is_new:
            times = self._new_times(typed, shown, by_hand)
        elif not all(shown.values()):
            # Not a page of ours.
            return {}
        else:
            times = with_moved_times(SimpleNamespace(**shown), by_hand)
        moved = {
            name: _as_sent(self.form[name], times[name])
            for name in MOVING
            # A box that somebody emptied stays empty, until the event moves.
            if times.get(name, typed[name]) != typed[name]
            and (typed[name] or the_event_moved or not shown[name])
        }
        if What.LOADING in moved and not the_event_moved:
            self.loading_passed = True
        return moved

    def _box_shown(self, name):
        try:
            return self.form.fields[name].clean(self.data.get(f"shown-{name}", ""))
        except ValidationError:
            return None

    def _new_times(self, typed, shown, by_hand):
        """The times of an estimate that is not saved yet: the usual ones, but for those that the
        person set. These move with the event."""
        first_day = typed["first_day"]
        first_moved = first_day - (shown["first_day"] or first_day)
        # While its box is empty, the last day is still the one that was shown. So a time back that
        # was set by hand stays where it is.
        moved_along = shown["last_day"] and shown["last_day"] + first_moved
        last_day = by_hand.get("last_day") or moved_along or first_day
        last_moved = last_day - (shown["last_day"] or last_day)
        usual = usual_times(first_day, last_day, self.now)
        set_before = self._set_by_hand()
        times, set_now = {"last_day": last_day}, []
        for name in TIMES:
            if name in by_hand:
                times[name] = by_hand[name]
                set_now.append(name)
            elif name in set_before and typed[name]:
                times[name] = typed[name] + (last_moved if name == What.BACK else first_moved)
                set_now.append(name)
            else:
                times[name] = getattr(usual, name)
        self.data["by_hand"] = " ".join(set_now)
        return times

    def _set_by_hand(self):
        return self.data.get("by_hand", "").split()

    @property
    def shows_times(self):
        """Whether the times stand open: the usual loading time has passed already, so the office
        looks at them (BOOK-24), or something about them must be looked at."""
        first_day = self.form.cleaned_data.get("first_day")
        return bool(
            self.data.get("times_open")
            or (self.is_saving and self.times_moved)
            or any(name in self.form.errors for name in ("last_day", *TIMES))
            or (
                self.is_new
                and first_day
                and What.LOADING not in self._set_by_hand()
                and usual_times(first_day, first_day, self.now).soonest
            )
        )

    # -----------------------------------------------------------------------
    # What a button asks for

    def do(self, asked):
        """Does what a button of the page asks, like "item:" with the key of an item. What is not
        known changes nothing."""
        what, _colon, about = asked.partition(":")
        act = {
            "event": self._take_event,
            "customer": self._pick_customer,
            "change_customer": self._change_customer,
            "new_customer": self._open_new_customer,
            "no_new_customer": self._back_to_the_customers,
            "save_customer": self._save_customer,
            "venue": self._pick_venue,
            "new_venue": self._open_new_venue,
            "no_new_venue": self._back_to_the_venues,
            "save_venue": self._save_venue,
            "item": self._add_item,
            "borrow": self._borrow,
            "new_borrowed": self._add_borrowed,
        }.get(what)
        if act:
            act(about)
            self._read()

    def _take_event(self, word):
        if word in USUAL_EVENTS:
            self.data["event"] = word

    def _pick_customer(self, key):
        key = key_of(key)
        customers = customer_selectors.customers_of(self.business)
        if customer := customers.filter(pk=key).first() if key else None:
            self._take_customer(customer)

    def _take_customer(self, customer):
        self.data |= {"customer": str(customer.pk), "customer_q": ""}
        self._close_new_customer()
        # Somebody may be typing the venue by now, so its boxes come back only when they must.
        if self.venue and self.venue.customer_id not in (None, customer.pk):
            # The home of the one who was picked before (VENUE-2).
            self.data |= {"venue": "", "venue_q": ""}
            self.home_left_out = True
            self.parts.add("venue")
        elif f"{NEW_VENUE}-is_home" in self.data:
            # The words that asked for the customer first go.
            self.parts.add("venue")

    def _change_customer(self, _about):
        """Back to the search, with the name of the one who was picked, so that one is found
        again with one tap."""
        if self.customer:
            self.data["customer_q"] = self.customer.name
            self.data |= {"customer": "", "customer_before": str(self.customer.pk)}
        self.parts.add("who")

    def _open_new_customer(self, _about):
        if NEW_CUSTOMER in self._open_parts():
            # A second tap. What stands typed there stays.
            return
        typed = tidy(self.data.get("customer_q", ""))
        opened_with = {"phone" if is_digits(typed) else "name": typed}
        form = CustomerForm(prefix=NEW_CUSTOMER, initial=opened_with)
        self.data |= _boxes_of(form) | {CUSTOMER_KEY: str(uuid.uuid7())}
        self.parts.add("who")
        self._opened_part = NEW_CUSTOMER

    def _back_to_the_customers(self, _about):
        """To the search, with what was typed so far."""
        if NEW_CUSTOMER not in self._open_parts():
            return
        name, phone = (self.data.get(f"{NEW_CUSTOMER}-{box}", "") for box in ("name", "phone"))
        self.data["customer_q"] = name or phone
        self._close_new_customer()

    def _close_new_customer(self):
        self._close(NEW_CUSTOMER)
        self.parts.add("who")

    def _save_customer(self, _about=""):
        """Adds the customer that is typed in place, and picks them (CUST-5). They stay, also when
        the estimate is never saved."""
        if NEW_CUSTOMER not in self._open_parts():
            return
        self.parts.add("who")
        form = CustomerForm(self.data, prefix=NEW_CUSTOMER)
        if form.is_valid():
            try:
                customer = self._add_in_place(add_customer, CUSTOMER_KEY, form.cleaned_data)
            except ValidationError as refused:
                refuse(form, refused)
                self.phone_holder = getattr(refused, "customer", None)
            else:
                self._take_customer(customer)
                return
        point_at_the_problem(form)
        self._refused_part[NEW_CUSTOMER] = form

    def _pick_venue(self, key):
        key = key_of(key)
        venues = selectors.venues_for(self.business, self.customer)
        if venue := venues.filter(pk=key).first() if key else None:
            self._take_venue(venue)

    def _take_venue(self, venue):
        self.data |= {"venue": str(venue.pk), "venue_q": str(venue)}
        self._close_new_venue()

    def _open_new_venue(self, _about):
        if NEW_VENUE in self._open_parts():
            return
        typed = "" if self.venue else tidy(self.data.get("venue_q", ""))
        boxes = _boxes_of(VenueForm(prefix=NEW_VENUE, initial={"name": typed}))
        # A box that is not ticked is not sent.
        del boxes[f"{NEW_VENUE}-is_home"]
        self.data |= boxes | {"venue": "", "venue_q": "", VENUE_KEY: str(uuid.uuid7())}
        self.parts.add("venue")
        self._opened_part = NEW_VENUE

    def _back_to_the_venues(self, _about):
        if NEW_VENUE not in self._open_parts():
            return
        self.data["venue_q"] = self.data.get(f"{NEW_VENUE}-name", "")
        self._close_new_venue()

    def _close_new_venue(self):
        self._close(NEW_VENUE)
        self.parts.add("venue")

    def _save_venue(self, _about=""):
        """Adds the venue that is typed in place, and picks it (VENUE-1, VENUE-2)."""
        if NEW_VENUE not in self._open_parts():
            return
        self.parts.add("venue")
        form = VenueForm(self.data, prefix=NEW_VENUE)
        if form.is_valid() and form.cleaned_data["is_home"] and self.customer is None:
            form.add_error("is_home", _("Pick the customer first."))
        if form.is_valid():
            typed = {
                "name": form.cleaned_data["name"],
                "town": form.cleaned_data["town"],
                "customer": self.customer if form.cleaned_data["is_home"] else None,
            }
            try:
                venue = self._add_in_place(services.add_venue, VENUE_KEY, typed)
            except ValidationError as refused:
                refuse(form, refused)
                self.venue_there = getattr(refused, "venue", None)
            else:
                self._take_venue(venue)
                return
        point_at_the_problem(form)
        self._refused_part[NEW_VENUE] = form

    def _add_in_place(self, add, key_box, typed):
        """Adds a customer or a venue under the key that the page has for it, and answers with it.
        An old page brought back by Back can have a key that was used already for something else
        than what is typed now. Then it gets a new key, and the page keeps that one, so the next
        send finds what this one added (BOOK-14)."""
        key = key_of(self.data.get(key_box)) or uuid.uuid7()
        try:
            added, is_new = add(self.business, key, **typed)
            is_it = is_new or _holds(added, typed)
        except Http404:
            # The home of another customer has this key.
            is_it = False
        if not is_it:
            key = uuid.uuid7()
            added, _now = add(self.business, key, **typed)
        self.data[key_box] = str(key)
        return added

    def _open_parts(self):
        if self.has_left:
            return set()
        return {part for part in (NEW_CUSTOMER, NEW_VENUE) if f"{part}-name" in self.data}

    def _close(self, prefix):
        self._refused_part.pop(prefix, None)
        for name in [name for name in self.data if name.startswith(f"{prefix}-")]:
            del self.data[name]

    def _add_item(self, key):
        """One more item, with 1 piece to type over. One that was taken off comes back."""
        key = key_of(key)
        if key is None or not stock_selectors.items_by_key(self.business, [key]):
            return
        self.data["item_q"] = ""
        self.parts.add("items")
        there = {line.item.pk: line for line in self.lines}
        if key in there and (there[key].pieces or there[key].pieces_out):
            return
        if key not in there and len(there) >= MOST_ITEMS:
            self.items_problem = services.TOO_MANY_ITEMS
            return
        (self.changed_rows if key in there else self.new_rows).add(key)
        opened_with = self.data.get(f"initial-line-{key}-pieces", "0")
        self.data |= {f"line-{key}-pieces": "1", f"initial-line-{key}-pieces": opened_with}

    def _borrow(self, key):
        """A short line made whole with borrowed pieces. Its own pieces go down by as many, so each
        piece is charged once (BORROW-5)."""
        line = next((line for line in self.lines if str(line.item.pk) == key), None)
        if line is None or line.standing is None or not line.standing.look.short:
            return
        stay, boxes = selectors.borrow_what_is_short(line.item, line.rent, line.standing.look)
        if self._add_borrowed(boxes=boxes):
            self.data[f"line-{key}-pieces"] = str(stay)
            self.changed_rows.add(line.item.pk)

    def _add_borrowed(self, _about="", *, boxes=None):
        if boxes is None and any(self._is_empty(one) for one in self.borrowed):
            # A second tap, or one that was never filled in: that one is there to type in.
            return False
        if len(self.borrowed) >= MOST_BORROWED:
            self.parts.add("items")
            self.items_problem = services.TOO_MANY_BORROWED
            return False
        key = uuid.uuid7()
        self.data |= _new_borrowed_boxes(key, boxes or {"pieces": 1})
        self.new_rows.add(key)
        return True

    def _is_empty(self, one):
        """Whether nothing is typed in a borrowed item yet, but for its 1 piece."""
        if one.form.only_cost:
            return False
        boxes = (one.form.add_prefix(name) for name in ("name", "lender", "rent", "cost"))
        return not one.is_taken_off and not any(tidy(self.data.get(box, "")) for box in boxes)

    # -----------------------------------------------------------------------
    # Saving it

    def is_ready(self):
        """Whether the form can be saved as it is typed. A customer or a venue that stands typed in
        place is saved first, so one tap is enough."""
        self.is_saving = True
        self._save_customer()
        self._read()
        if not any(tidy(self.data.get(f"{NEW_VENUE}-{box}", "")) for box in ("name", "town")):
            # Opened and left empty: the venue can wait (BOOK-3).
            self._close_new_venue()
        self._save_venue()
        self._read()
        day = self.form.cleaned_data.get("first_day")
        if day and (self.is_new or "first_day" in self.form.changed_data):
            # The save looks at it too. Said here, it comes together with what is missing.
            if why := services.why_not_on(day, self.now):
                self.form.add_error("first_day", why)
        if "first_day" in self.form.errors:
            # They are filled in from the event's date, so only that one is asked for.
            for name in ("last_day", *TIMES):
                if not self.data.get(name):
                    self.form.errors.pop(name, None)
        elif self.loading_passed:
            said = _(
                "The loading time has passed, so a new one is filled in. Look at the times, then "
                "save again."
            )
            self.form.add_error(None, said)
        elif self.times_moved:
            self.form.add_error(
                None, _("The times moved with the event. Look at them, then save again.")
            )
        rows = [*self.lines, *self.borrowed]
        if self.takes_pieces and not any(row.pieces or row.form.errors for row in rows):
            self.items_problem = _("Add at least one item.")
        return not (
            self._refused_part
            or self.items_problem
            or self.form.errors
            or any(row.form.errors for row in rows)
        )

    def to_make(self):
        """Everything that make_estimate() needs."""
        return self.form.cleaned_data | {
            "pieces": {line.item.pk: line.pieces for line in self.lines if line.pieces},
            "borrowed": {one.key: one.form.cleaned_data for one in self.borrowed if one.pieces},
        }

    def begin_a_new_one(self, made_before):
        """Makes this the form of another estimate, with everything that is typed in it, because it
        made one already (BOOK-14). What is borrowed belongs to that one, so it gets new keys."""
        self.made_before = made_before
        new_keys = defaultdict(lambda: str(uuid.uuid7()))
        self.data = {
            BORROWED_KEY.sub(lambda found: new_keys[found.group()], name): value
            for name, value in self.data.items()
        }
        self._read()

    def is_saved_as(self, booking):
        """Whether this is the form that made this booking, sent again (BOOK-14)."""
        # On a copy, and it saves nothing: a customer or a venue that is typed in place is taken
        # back, and still stands typed on this one. The copy is read as it was at that save,
        # because a filled-in loading time can have passed since then (BOOK-24).
        made_at = selectors.when_it_was_made(self.business, self.branch, booking)
        same_boxes = TypedBooking(
            self.business, self.branch, self.data | self._times_sent, now=made_at
        )
        with transaction.atomic():
            is_same = same_boxes._is_saved_as(booking)
            transaction.set_rollback(True)
        # Where a key was used for something else, the next save goes on with the new one.
        self.data |= {
            box: same_boxes.data[box] for box in (CUSTOMER_KEY, VENUE_KEY) if box in self.data
        }
        return is_same

    def _is_saved_as(self, booking):
        if not self.is_ready():
            return False
        typed = self.to_make()
        pieces, borrowed = typed.pop("pieces"), typed.pop("borrowed")
        lines = selectors.lines_of(self.business, self.branch, [booking])
        there = selectors.borrowed_of(self.business, self.branch, booking)
        return (
            _holds(booking, typed)
            and pieces == {line.item_id: line.pieces for line in lines}
            and borrowed.keys() == {one.pk for one in there}
            and all(_holds(one, borrowed[one.pk]) for one in there)
        )

    def to_change(self):
        """Everything that change_booking() needs: only what this person changed (BOOK-16)."""
        changes = self.form.changes()
        if changes.keys() & {"first_day", "last_day"}:
            # As the page shows them, also those that nobody touched (BOOK-4).
            changes |= {name: self.form.cleaned_data[name] for name in ("last_day", *TIMES)}
        edits = {one.key: self._borrowed_edit(one) for one in self.borrowed}
        return {
            "changes": changes,
            "pieces": {
                line.item.pk: Edit(self._opened_with(line.form)["pieces"] or 0, line.pieces)
                for line in self.lines
                if line.form.changed_data
            },
            "borrowed": {key: edit for key, edit in edits.items() if edit},
            "left_mark": self.data.get("left_mark"),
        }

    def _borrowed_edit(self, one):
        if one.form.is_new:
            return None if one.is_taken_off else Edit({}, one.form.cleaned_data)
        if not one.form.changed_data:
            return None
        changes = {"pieces": 0} if one.is_taken_off else one.form.changes()
        return Edit(self._opened_with(one.form), changes)

    def _opened_with(self, form):
        """What each box held when the page opened."""
        return {
            name: self._opened_box(field, form.add_initial_prefix(name))
            for name, field in form.fields.items()
        }

    def _opened_box(self, field, hidden):
        """What the hidden box says that a box held. None when that cannot be, on what is not a page
        of ours: then nothing is saved, and the form says what is there now (BOOK-16)."""
        try:
            return field.to_python(self.data.get(hidden, ""))
        except ValidationError:
            return None

    # -----------------------------------------------------------------------
    # When it is refused

    def refused_by(self, refusal, now):
        """Takes the form back that a service refused. Everything typed stays, with why, and the
        counts are read again."""
        self.now = now
        changed_meanwhile = self._catch_up(refusal) if self.booking else False
        self._read()
        if isinstance(refusal, services.PiecesShort):
            self.form.add_error(None, _("Not saved: some pieces are short."))
        refuse(self.form, refusal)
        if self.not_kept:
            names = "; ".join(dict.fromkeys(self.not_kept))
            said = _("Not kept, because it cannot change any more: %(names)s.")
            self.form.add_error(None, said % {"names": names})
        if isinstance(refusal, services.ChangedMeanwhile):
            # The boxes that both changed are named just above, with what the other one typed.
            if said := self._whose_stands_now(refusal.taken, changed_meanwhile):
                self.form.add_error(None, said)
        elif changed_meanwhile:
            said = _("Somebody else changed this meanwhile. What they changed shows here now.")
            self.form.add_error(None, said)

    def _whose_stands_now(self, taken, has_more):
        """Says whose number a box holds now, when two people changed it (BOOK-16). `taken` is each
        line or borrowed item with the boxes that both changed. `has_more` says that the other one
        changed something else too."""
        said = []
        # Never a promise that the next save breaks, so it is said only when all of them stand.
        if all(self._still_stands(one, box) for one, boxes in taken for box in boxes):
            said.append(_("What you typed there still stands, and your next save keeps it."))
        if has_more:
            said.append(_("What else they changed shows here now."))
        return " ".join(said)

    def _still_stands(self, one, box):
        """Whether what this person typed in a box that both changed is still in the form. It is not
        when the box can change no more, or when the item was taken off and only something else of
        it was typed: it comes back only with its count."""
        row = f"line-{one.item_id}" if isinstance(one, BookingLine) else f"borrowed-{one.pk}"
        name = f"{row}-{box}"
        return name in self.data and self.data[name] != self.data.get(f"initial-{name}")

    def _catch_up(self, refusal):
        """Puts what somebody else saved meanwhile into the boxes that this person did not touch,
        so the next save is about what is really there (BOOK-16). Answers whether there was any.

        When the booking left meanwhile, came back or was undone, the form becomes the one of now:
        with every box that can change, and `not_kept` names what was typed in the others."""
        self.booking = selectors.find_booking(self.business, self.branch, self.booking.pk)
        there = TypedBooking.saved(self.business, self.branch, self.booking, now=self.now).data
        # The rows whose box both changed. The page says what each holds now, so the next save of
        # it is meant.
        told = {}
        for one in getattr(refusal, "there", []):
            is_line = isinstance(one, BookingLine)
            told |= (
                _line_boxes(one.item_id, one.pieces)
                if is_line
                else _saved_borrowed_boxes(one, self.booking)
            )
        there |= told
        self._let_go(there)

        sent = {**self.data, **there}
        names = [name.removeprefix("initial-") for name in sent if name.startswith("initial-")]
        touched = {
            name for name in names if self.data.get(name) != self.data.get(f"initial-{name}")
        }
        touched_rows = {name.rpartition("-")[0] for name in touched}
        changed = False
        for name in names:
            opened = self.data.get(f"initial-{name}")
            if name not in there:
                # Somebody took the row off. One that opened with 0 was added on this page and set
                # back to 0, so it goes with no word.
                if name.rpartition("-")[0] not in touched_rows:
                    changed = changed or opened != "0"
                    del self.data[name], self.data[f"initial-{name}"]
                continue
            if name not in touched:
                # A box that this page did not have says nothing about somebody else.
                changed = changed or opened not in (None, there[name])
                self.data[name] = there[name]
                if name in MOVING:
                    self.data[f"shown-{name}"] = there[name]
                if name == "venue":
                    self.data["venue_q"] = there["venue_q"]
            if name not in touched or name in told:
                self.data[f"initial-{name}"] = there[name]
        for name in MOVING:
            if f"shown-{name}" in there:
                self.data.setdefault(f"shown-{name}", there[f"shown-{name}"])
        self.data |= {name: there[name] for name in ("opened_as", "left_mark")}
        return changed

    def _let_go(self, there):
        """Drops the boxes that the form of now has no more (BOOK-15), and names what this person
        typed in them. `there` is the form of now, as it opens."""
        takes_pieces = there["opened_as"] in services.TAKES_PIECES
        rows_there = {name.rpartition("-")[0] for name in there}

        def is_gone(name):
            if name in there:
                return False
            if row := ROW_BOX.fullmatch(name):
                # A row that somebody took off is no matter of this: _catch_up() says so.
                return row["row"] in rows_there or not takes_pieces
            return name in services.TYPED

        gone = [name for name in self.data if is_gone(name)]
        typed = {name for name in gone if self.data[name] != self.data.get(f"initial-{name}")}
        self.not_kept = [self._word_for(name) for name in gone if name in typed]
        if What.BACK in there and self._back_moved_with(typed & {What.FIRST_DAY, What.LAST_DAY}):
            # The event stays where it was, so its time back does too.
            self.data[What.BACK] = self.data[f"initial-{What.BACK}"]
        for name in gone:
            del self.data[name]
            self.data.pop(f"initial-{name}", None)

    def _back_moved_with(self, days):
        """Whether the time back is there only because these days were typed, and not by hand."""
        if not days:
            return False
        fields, typed = self.form.fields, self.form.cleaned_data
        opened = {name: self._opened_box(fields[name], f"initial-{name}") for name in MOVING}
        if not all(opened.values()):
            # Not a page of ours.
            return False
        moved = with_moved_times(SimpleNamespace(**opened), {name: typed[name] for name in days})
        return typed["back_at"] == moved["back_at"]

    def _word_for(self, name):
        """What a person calls this box: its label, or the name of its item."""
        row = ROW_BOX.fullmatch(name)
        if row is None:
            return str(What(name).label)
        lines = {f"line-{line.item.pk}": line.item.name for line in self.lines}
        borrowed = self.data.get(f"{row['row']}-name")
        return lines.get(row["row"]) or borrowed or _("Borrowed item")

    def point_at_the_problems(self):
        """The first wrong box of each form asks for the keyboard, and the browser takes the first
        of them on the page."""
        for form in (self.form, *(row.form for row in (*self.lines, *self.borrowed))):
            point_at_the_problem(form)

    # -----------------------------------------------------------------------
    # What the page shows

    @property
    def shown(self):
        """The days and times that this page shows, sent back with the next ask (BOOK-4)."""
        return {name: self.data.get(f"shown-{name}", "") for name in MOVING}

    @property
    def groups(self):
        """Every category with its lines, also one with none: the page adds a new line there."""
        return [
            (category, [line for line in self.lines if line.item.category_id == category.pk])
            for category in stock_selectors.categories_of(self.business)
        ]

    @property
    def found_customers(self):
        search = self.data.get("customer_q", "")
        return Found.first_of(customer_selectors.customers_to_pick(self.business, search))

    @property
    def found_venues(self):
        """The venues that match what is typed, until one is picked."""
        if self.venue:
            return Found([])
        search = self.data.get("venue_q", "")
        return Found.first_of(selectors.venues_to_pick(self.business, self.customer, search))

    @property
    def pieces(self):
        return sum(row.pieces for row in (*self.lines, *self.borrowed))

    @property
    def rent(self):
        return sum((row.amount for row in (*self.lines, *self.borrowed)), Decimal("0"))

    @property
    def items_short(self):
        return sum(bool(line.standing and line.standing.look.short) for line in self.lines)


# ---------------------------------------------------------------------------
# The boxes as a page sends them


def _unbound(business, customer, now, **more):
    today = timezone.localdate(now)
    return BookingForm(business=business, customer=customer, today=today, **more)


def _boxes_of(form):
    """Every box of a form as a browser would send it, with what it opened with."""
    boxes = {}
    for box in form:
        sent = _as_sent(box, box.value())
        boxes[box.html_name] = sent
        if box.field.show_hidden_initial:
            boxes[box.html_initial_name] = sent
    return boxes


def _as_sent(box, value):
    sent = box.field.widget.format_value(box.field.prepare_value(value))
    # A choice of a few gives a list.
    return str((sent[0] if isinstance(sent, list) else sent) or "")


def _line_boxes(item, pieces):
    return {f"line-{item}-pieces": str(pieces), f"initial-line-{item}-pieces": str(pieces)}


def _saved_borrowed_boxes(one, booking):
    """The boxes of a saved borrowed item of this booking."""
    opened_with = {name: getattr(one, name) for name in BorrowedForm.base_fields}
    only_cost = What.PIECES not in services.may_change_of(booking, one)
    form = BorrowedForm(prefix=f"borrowed-{one.pk}", initial=opened_with, only_cost=only_cost)
    return _boxes_of(form)


def _new_borrowed_boxes(key, boxes):
    return _boxes_of(BorrowedForm(prefix=f"borrowed-{key}", initial=boxes, is_new=True))


def _ask_first(form):
    """What is typed next in a part that just opened: its first empty box, or a count of 1 to type
    over."""
    empty = (box.name for box in form if not box.value())
    first = next(empty, "pieces")
    form.fields[first].widget.attrs["autofocus"] = True


def _keys_in(data, pattern):
    """The keys in the names of these boxes, in the order of the page."""
    keys = (key_of(found["key"]) for name in data if (found := pattern.fullmatch(name)))
    return [key for key in dict.fromkeys(keys) if key]


def key_of(text):
    """A key that the page sent, or None when it is no key at all."""
    try:
        return uuid.UUID(text or "")
    except ValueError:
        return None


def _holds(record, typed):
    """Whether a saved record holds just what is typed in these boxes. Two texts are the same when
    their words are, wherever a line ends: some boxes keep their lines, and some do not."""
    return all(_flat(value) == _flat(getattr(record, name)) for name, value in typed.items())


def _flat(value):
    return tidy(value) if isinstance(value, str) else value
