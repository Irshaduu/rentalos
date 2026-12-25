"""Reading the bookings: how their pieces stand, their list, the page of one, the calls that are
due, what changed, and the venues (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md and docs/rules/availability.md.
"""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from itertools import groupby
from typing import NamedTuple
from uuid import UUID

from django.db.models import Count, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bookings.balance import balances_of
from apps.bookings.hand_overs import hand_overs
from apps.bookings.models import (
    ABOUT_MONEY,
    HOLDING,
    Booking,
    BookingChange,
    BookingLine,
    BorrowedItem,
    FollowUp,
    Status,
    StatusChange,
    Venue,
)
from apps.core.searches import asked_words, is_found
from apps.core.text import named_file, one_spelling, tidy, words_of
from apps.stock.availability import TripLook, look_at_trip
from apps.stock.holds import Hold, HoldKind, holds_of
from apps.stock.models import Item
from apps.stock.selectors import items_by_key, pieces_owned
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of

# ---------------------------------------------------------------------------
# A booking


def _bookings(business, branch):
    return (
        Booking.objects.for_business(business)
        .for_branch(branch)
        .select_related("customer", "venue")
    )


def find_booking(business, branch, key):
    """This branch's estimate or booking, or not found."""
    booking = get_object_or_404(_bookings(business, branch), pk=key)
    # The same records, known already, so nobody reads them again.
    booking.business, booking.branch = business, branch
    return booking


def saved_booking(business, branch, key):
    """The booking this form already made, or None (docs/ARCHITECTURE.md, Saving once)."""
    return _bookings(business, branch).filter(pk=key).first()


def lines_of(business, branch, bookings):
    """The lines of these bookings, in the order of every list and of the Loading Sheet: the
    categories in theirs, then the items by name. One taken off is on none of them (BOOK-18).
    Never with a purchase price (STOCK-15), and of a photo only the key that makes its address
    (STOCK-18)."""
    lines = list(
        BookingLine.objects.for_business(business)
        .for_branch(branch)
        .filter(booking__in=bookings, pieces__gt=0)
        .select_related("item__category")
        .defer("item__purchase_price")
        .annotate(photo_key=F("item__photo__pk"))
        .order_by("item__category__place", Lower("item__name"), "item_id")
    )
    for line in lines:
        # Where components/tile.html looks for it.
        line.item.photo_key = line.photo_key
    return lines


def borrowed_of(business, branch, booking):
    """What was borrowed for a booking, in the order it was added (BORROW-1)."""
    return _borrowed_of_each(business, branch, [booking])


def ever_borrowed_of(business, branch, booking):
    """Every borrowed item saved on a booking, also one that was taken off: it stays there with 0
    pieces (BOOK-18)."""
    borrowed = BorrowedItem.objects.for_business(business).for_branch(branch)
    return list(borrowed.filter(booking=booking).order_by("pk"))


def _borrowed_of_each(business, branch, bookings):
    borrowed = BorrowedItem.objects.for_business(business).for_branch(branch)
    return list(borrowed.filter(booking__in=bookings, pieces__gt=0).order_by("pk"))


def pieces_held(business, branch, booking):
    """How many pieces of the stock a booking holds. Borrowed ones are never stock (BORROW-2)."""
    lines = BookingLine.objects.for_business(business).for_branch(branch)
    return lines.filter(booking=booking).aggregate(held=Sum("pieces"))["held"] or 0


# ---------------------------------------------------------------------------
# The load that waits


@dataclass(frozen=True)
class WaitingLoad:
    """What waits to leave the godown for one booking: all of it, or what was added after it went
    Out, for a second trip (GODOWN-11). A part of it is a line or a borrowed item, and `waiting` its
    pieces."""

    #: Both in the order of the Loading Sheet (GODOWN-4).
    lines: list
    borrowed: list
    is_second: bool
    #: Says what the load holds. A page keeps it, and a save that comes with another one knows that
    #: the booking changed meanwhile.
    mark: str

    @property
    def parts(self):
        return [*self.lines, *self.borrowed]

    @property
    def pieces(self):
        return sum(part.waiting for part in self.parts)


def waiting_load(business, branch, booking):
    return waiting_loads(business, branch, [booking])[booking.pk]


def waiting_loads(business, branch, bookings):
    """The load of each booking, by its key, with two queries however many there are. Only one that
    is Booked or Out has pieces that wait."""
    holding = [booking for booking in bookings if booking.status in HOLDING]
    lines, borrowed = defaultdict(list), defaultdict(list)
    if holding:
        for line in lines_of(business, branch, holding):
            lines[line.booking_id].append(line)
        for one in _borrowed_of_each(business, branch, holding):
            borrowed[one.booking_id].append(one)
    return {one.pk: _load_of(one, lines[one.pk], borrowed[one.pk]) for one in bookings}


def _load_of(booking, lines, borrowed):
    # Those that left are in the mark too: a second trip with the pieces of the first one is
    # another load.
    held = (f"{part.pk} {part.pieces} {part.pieces_out}" for part in [*lines, *borrowed])
    return WaitingLoad(
        lines=[line for line in lines if line.waiting],
        borrowed=[one for one in borrowed if one.waiting],
        is_second=booking.status == Status.OUT,
        mark=_mark_of(held),
    )


def mark_of_what_left(parts):
    """Says which pieces of these lines and borrowed items have left the godown. The form of a
    booking keeps it, so a save knows when a load left, or was undone, while it was open."""
    return _mark_of(f"{part.pk} {part.pieces_out}" for part in parts if part.pieces_out)


def _mark_of(words):
    return hashlib.sha256("\n".join(sorted(words)).encode()).hexdigest()


# ---------------------------------------------------------------------------
# How its pieces stand


@dataclass(frozen=True)
class LineLook:
    """A line of a booking, and how its item stands over the booking's own trip."""

    line: BookingLine
    look: TripLook

    @property
    def holders(self):
        """What holds its short pieces, each booking once, a load past its day first (AVAIL-13)."""
        return _each_booking_once(self.look.held_by)

    @property
    def holders_anyway(self):
        """The same, for the pieces that are short even when everything comes back."""
        return _each_booking_once(self.look.held_anyway_by)

    @property
    def short_in_red(self):
        """The short pieces but for those that come any moment, from a load due earlier today: they
        are a plain hand-over (AVAIL-19)."""
        return self.look.short - sum(load.pieces for load in self.look.due_today)


@dataclass(frozen=True)
class Holder:
    """A booking that has pieces of a short item, and how many, as the item's box says it."""

    booking: UUID
    number: int
    customer: str
    days_late: int
    #: Like "3 Out, 2 booked": what waits for a second trip is not Out yet, and one that came back
    #: with a broken piece holds only that one.
    has: str


#: What a booking has, in this order.
HELD_WORDS = {
    HoldKind.OUT: gettext_lazy("%(n)s Out"),
    HoldKind.BOOKED: gettext_lazy("%(n)s booked"),
    HoldKind.MISSING: gettext_lazy("%(n)s missing"),
    HoldKind.BROKEN: gettext_lazy("%(n)s broken"),
}


def _each_booking_once(holds):
    of_booking = defaultdict(list)
    for hold in holds:
        of_booking[hold.booking].append(hold)
    return [
        Holder(of_it[0].booking, of_it[0].number, of_it[0].customer, _late(of_it), _has(of_it))
        for of_it in of_booking.values()
    ]


def _late(holds):
    return max(hold.days_late for hold in holds)


def _has(holds):
    pieces = Counter()
    for hold in holds:
        pieces[hold.kind] += hold.pieces
    return ", ".join(
        word % {"n": floatformat(pieces[kind], "0g")}
        for kind, word in HELD_WORDS.items()
        if pieces[kind]
    )


@dataclass(frozen=True)
class OtherLoad:
    """The load of another booking that this one shares pieces with: how many of each item."""

    hold: Hold
    #: Each item with its pieces.
    items: list

    @property
    def pieces(self):
        return sum(pieces for _item, pieces in self.items)


def _by_load(parts):
    """The loads that these pieces come from or go to, each once. A part is a hold, the item, and
    how many of its pieces."""
    loads = {}
    for hold, item, pieces in parts:
        # The pieces of one booking that are out, and those that wait to leave, are two loads.
        load = loads.setdefault((hold.booking, hold.kind), OtherLoad(hold, []))
        load.items.append((item, pieces))
    return list(loads.values())


@dataclass(frozen=True)
class BookingLook:
    """How the pieces of one booking stand: its lines in the order of every list, what it waits
    for, and where its pieces go next."""

    lines: list
    #: The hand-overs into this booking and out of it (AVAIL-18). A load that a short line of it
    #: names already (`due_today`) is not among the first: it is said once, with what is short.
    waits_for: list
    gives_to: list

    @property
    def short(self):
        """The lines that cannot have all their pieces as things stand now."""
        return [line for line in self.lines if line.look.short]

    @property
    def short_anyway(self):
        """The lines that are short even when everything comes back (AVAIL-19)."""
        return [line for line in self.lines if line.look.short_anyway]

    @property
    def pieces_short_anyway(self):
        return sum(line.look.short_anyway for line in self.lines)

    @property
    def pieces_short_in_red(self):
        return sum(line.short_in_red for line in self.lines)

    @property
    def late_loads(self):
        """The late loads that short lines wait for, the longest late first (AVAIL-19)."""
        parts = [
            (load.hold, one.line.item, load.pieces) for one in self.lines for load in one.look.late
        ]
        return sorted(_by_load(parts), key=lambda load: load.hold.back_at)

    @property
    def comes_from(self):
        """The loads whose pieces this booking waits for as planned, the first one back first: every
        hand-over into it, and what was due back earlier today (AVAIL-18, AVAIL-19)."""
        items = {one.line.item_id: one.line.item for one in self.lines}
        parts = [
            (load.hold, one.line.item, load.pieces)
            for one in self.lines
            for load in one.look.due_today
        ] + [(hand.given_by, items[hand.item], hand.pieces) for hand in self.waits_for]
        return sorted(_by_load(parts), key=lambda load: load.hold.back_at)

    @property
    def goes_to(self):
        """The loads that take pieces of this booking next, the first one to leave first."""
        items = {one.line.item_id: one.line.item for one in self.lines}
        parts = [(hand.taken_by, items[hand.item], hand.pieces) for hand in self.gives_to]
        return sorted(_by_load(parts), key=lambda load: load.hold.starts)


def look_at_bookings(business, branch, bookings, now):
    """How the pieces of each booking stand, by its key. Every page asks here, and so does the
    check of a save, so all of them say the same number (AVAIL-17). An estimate is looked at as if
    it were booked; one that is counted or cancelled needs nothing any more.

    The queries stay the same however many bookings there are.
    """
    lines = lines_of(business, branch, bookings)
    items = list({line.item_id: line.item for line in lines}.values())
    owned, holds = _counted(business, branch, items, now)

    waits_for, gives_to = defaultdict(list), defaultdict(list)
    for item in items:
        for hand in hand_overs(owned[item.pk], holds[item.pk], now):
            waits_for[hand.taken_by.booking].append(hand)
            gives_to[hand.given_by.booking].append(hand)

    looks = defaultdict(list)
    by_key = {booking.pk: booking for booking in bookings}
    for line in lines:
        booking = by_key[line.booking_id]
        look = look_at_trip(
            owned[line.item_id],
            holds[line.item_id],
            line.pieces if booking.status in (Status.ESTIMATE, *HOLDING) else 0,
            _leaves_at(booking, booking.loading_at, now),
            booking.back_at,
            now,
            already_out=line.pieces_out,
            booking=booking.pk,
        )
        looks[booking.pk].append(LineLook(line, look))
    return {
        booking.pk: BookingLook(
            looks[booking.pk],
            _not_said_yet(waits_for[booking.pk], looks[booking.pk]),
            gives_to[booking.pk],
        )
        for booking in bookings
    }


def _leaves_at(booking, loading_at, now):
    """From when a booking asks for the pieces that are still here. Once it is Out, what waits has
    no loading time: it leaves at any moment (GODOWN-11)."""
    return now if booking is not None and booking.status == Status.OUT else loading_at


def _not_said_yet(hands, lines):
    """The hand-overs without those from a load of today that a short line names (AVAIL-19). That
    one counts the busiest moment of the trip, and a hand-over only the order of the loads, so
    together they could give two numbers for one load."""
    said = {(one.line.item_id, load.hold.booking) for one in lines for load in one.look.due_today}
    return [hand for hand in hands if (hand.item, hand.given_by.booking) not in said]


@dataclass(frozen=True)
class LeftShort:
    """A booking that a save of another one left short, and how many pieces it misses now."""

    booking: Booking
    pieces: int


def short_beside(business, branch, booking, now):
    """How many pieces the other bookings are short of the items of this one, by the key of their
    line. A page asks before it saves, so left_short() knows what the save changed."""
    looked_at = _look_beside(business, branch, booking, now)
    return {one.line.pk: one.short_in_red for _other, look in looked_at for one in look.short}


def left_short(business, branch, booking, now, *, before):
    """The other bookings that a save of this one left short, the first one to leave first
    (AVAIL-15): this one holds their pieces, and they miss more than `before` the save
    (short_beside()). It counts what their own pages show in red."""
    found = []
    for other, look in _look_beside(business, branch, booking, now):
        pieces = sum(
            one.short_in_red
            for one in look.short
            if one.short_in_red > before.get(one.line.pk, 0)
            and any(hold.booking == booking.pk for hold in one.holders)
        )
        if pieces:
            found.append(LeftShort(other, pieces))
    return found


def _look_beside(business, branch, booking, now):
    """Each other booking that needs an item of this one, with its look, the first one to leave
    first. The queries stay the same however many there are."""
    lines = BookingLine.objects.for_business(business).for_branch(branch)
    # A line of this one that has no pieces now counts too: an undo can give them back.
    items = lines.filter(booking=booking).values("item")
    needing = lines.filter(item__in=items, pieces__gt=0).values("booking")
    others = list(
        _bookings(business, branch)
        .filter(status__in=HOLDING, pk__in=needing)
        .exclude(pk=booking.pk)
        .order_by("loading_at", "number")
    )
    looks = look_at_bookings(business, branch, others, now)
    return [(other, looks[other.pk]) for other in others]


def look_at_items(
    business, branch, pieces, *, loading_at, back_at, now, booking=None, already_out=None
):
    """How each item stands over a trip that is still being typed (BOOK-8), by its key. `pieces` is
    how many of each item the trip needs, by the item. The save counts in the same way.

    `booking` is the booking being changed, whose own pieces are left out. `already_out` is how many
    of them have left, by the key of their item: only the others can be short.
    """
    owned, holds = _counted(business, branch, pieces, now)
    already_out = already_out or {}
    return {
        item.pk: look_at_trip(
            owned[item.pk],
            holds[item.pk],
            needed,
            _leaves_at(booking, loading_at, now),
            back_at,
            now,
            already_out=already_out.get(item.pk, 0),
            booking=booking and booking.pk,
        )
        for item, needed in pieces.items()
    }


def _counted(business, branch, items, now):
    return pieces_owned(business, branch, items), holds_of(business, branch, items, now)


def borrow_what_is_short(item, rent, look):
    """A short line made whole with borrowed pieces (BORROW-5). Answers with the pieces that stay
    on the item's own line, and the boxes of the borrowed one. Each piece is charged once, at the
    rent of the line."""
    return look.needed - look.short, {"name": item.name, "pieces": look.short, "rent": rent}


# ---------------------------------------------------------------------------
# Its money


@dataclass(frozen=True)
class RentAndCost:
    """The rent of a booking, and what was borrowed for it cost us. For a role that sees money
    (ROLE-18), and on no paper (BORROW-6)."""

    #: Of its items and of what was borrowed.
    rent: Decimal
    #: What is charged beside the rent. Only the app `bills` knows it.
    charges: Decimal
    cost: Decimal
    #: The borrowed items whose cost is not known yet, so it is in no sum.
    cost_not_known: list
    #: Whether the cost of any of them is known. With none, a cost of 0 would be wrong.
    knows_a_cost: bool

    @property
    def left(self):
        """Below 0 when what was borrowed cost more than all of it."""
        return self.rent + self.charges - self.cost


def rent_and_cost(lines, borrowed, *, charges=Decimal("0")):
    """Added up from the lines and the borrowed items of one booking."""
    return RentAndCost(
        rent=sum((line.amount for line in [*lines, *borrowed]), Decimal("0")),
        charges=charges,
        cost=sum((one.pieces * one.cost for one in borrowed if one.cost is not None), Decimal("0")),
        cost_not_known=[one for one in borrowed if one.cost is None],
        knows_a_cost=any(one.cost is not None for one in borrowed),
    )


# ---------------------------------------------------------------------------
# The list


@dataclass(frozen=True)
class ShownStatus:
    """The status of a booking as a page says it: its word, and the tone of its badge."""

    word: str
    tone: str = ""
    #: The balance of one that is Balance due, for a page that names it.
    to_pay: Decimal | None = None


def shown_statuses(business, branch, bookings, now, *, with_money):
    """What a page says each of these bookings is, by its key. The queries stay the same however
    many there are. `with_money` is True only for a role that sees money (ROLE-18)."""
    balances = balances_of(business, branch, bookings) if with_money else {}
    return {
        booking.pk: shown_status(
            booking, now, with_money=with_money, balance=balances.get(booking.pk)
        )
        for booking in bookings
    }


def shown_status(booking, now, *, with_money, balance=None):
    """What a page says a booking is. What is late or has passed is worked out here, and never
    saved (BOOK-2). That a bill is still to make, and whether it is paid, is said only to a role
    that sees money. A list asks shown_statuses(), which knows each `balance`."""
    if _has_passed(booking, now):
        return ShownStatus(_("Date passed"))
    if booking.status == Status.ESTIMATE:
        return ShownStatus(booking.get_status_display(), "brand")
    if booking.days_late(now):
        late = _("Not back yet") if booking.status == Status.OUT else _("Not marked Out")
        return ShownStatus(late, "danger")
    if booking.status == Status.BACK and with_money:
        return ShownStatus(_("Bill to make"), "warning")
    if balance is not None and with_money:
        # Paid too when there is money to give back (BILL-21).
        if balance > 0:
            return ShownStatus(_("Balance due"), "warning", to_pay=balance)
        return ShownStatus(_("Paid"), "success")
    return ShownStatus(booking.get_status_display())


@dataclass(frozen=True)
class BookingRow:
    """A booking on a list, with its pieces and its rent, those of borrowed items too."""

    booking: Booking
    status: ShownStatus
    pieces: int
    rent: Decimal


@dataclass(frozen=True)
class Month:
    """The bookings of one month, by the first day of their event."""

    first: date
    rows: list
    #: Whether these are estimates whose date has passed, which stand after the others.
    date_passed: bool = False


@dataclass(frozen=True)
class Call:
    """A follow-up that is due."""

    follow_up: FollowUp
    days_late: int
    rent: Decimal


@dataclass(frozen=True)
class Chip:
    """A part of the bookings to pick, with how many of them match the search."""

    key: str
    name: str
    count: int
    lit: bool


@dataclass(frozen=True)
class BookingList:
    """The bookings as one person asked for them."""

    #: Of the whole list, whatever was searched: those booked and not Out yet, the estimates that
    #: still wait for an answer, and all of them.
    booked: int
    waiting: int
    booking_count: int
    search: str
    chips: list
    calls: list
    months: list
    #: Those that are over, as far as the list shows them.
    over: Part
    #: How many match under the other chips, when none does under the lit one.
    found_elsewhere: int

    @property
    def picked(self):
        return next(chip for chip in self.chips if chip.lit)

    @property
    def shown_count(self):
        return sum(len(month.rows) for month in self.months)


OPEN = "open"

#: What a list can show, in the order of its chips: everything still to do, or one status.
SHOWN = {
    OPEN: gettext_lazy("Open"),
    Status.ESTIMATE: gettext_lazy("Estimates"),
    **{status: status.label for status in Status if status != Status.ESTIMATE},
}

#: Work that is over: the newest first.
OVER = (Status.BILLED, Status.CANCELLED)

#: How many of those that are over a part of the list has, at least: its months are whole (BOOK-26).
PART = 100


class Part(NamedTuple):
    """The newest of those that are over, as far as they are shown (BOOK-26)."""

    shown: list
    #: How many older ones there are, and the first and the last month of the part they begin with.
    left: int
    next_month: date | None
    next_until: date | None

    @property
    def shown_from(self):
        """The oldest month that is shown."""
        return self.shown[-1].first_day


def _part_of(over, until):
    """The first part of these, or everything down to the month `until`. They stand the newest
    first. Whatever is over stays on the list for good, so it is never drawn at once."""

    def last_month_of(some):
        return some[:PART][-1].first_day.replace(day=1)

    if not over:
        return Part([], 0, None, None)
    down_to = min(until or date.max, last_month_of(over))
    shown = [booking for booking in over if booking.first_day >= down_to]
    older = over[len(shown) :]
    if not older:
        return Part(shown, 0, None, None)
    return Part(shown, len(older), older[0].first_day.replace(day=1), last_month_of(older))


def booking_list(
    business, branch, *, now, search="", show="", until=None, with_calls=False, with_money=False
):
    """This branch's estimates and bookings by the date of their event, that match a search, under
    one chip. `show` is the key of a chip; one that is not there shows the open ones.

    The nearest event stands first, because its work is next. Estimates whose date has passed are
    not open (FOLLOW-5): they stand at the end of the estimates, the newest first, like everything
    that is over. Those come in parts, down to the month `until` (BOOK-26). The calls that are due
    come first of all, for a role that makes them (FOLLOW-3), until something is searched.
    """
    # All of them, for the counts and the search, with each customer and each venue read once.
    every = list(
        Booking.objects.for_business(business)
        .for_branch(branch)
        .prefetch_related("customer", "venue")
        .order_by("first_day", "number")
    )
    words = asked_words(search)
    found = [booking for booking in every if _is_found(booking, words)]
    show = show if show in SHOWN else OPEN

    def under(key, bookings):
        if key == OPEN:
            return [booking for booking in bookings if _is_open(booking, now)]
        return [booking for booking in bookings if booking.status == key]

    of_the_chip = under(show, found)
    is_over = {one.pk for one in of_the_chip if show in OVER or _has_passed(one, now)}
    coming = [one for one in of_the_chip if one.pk not in is_over]
    part = _part_of([one for one in of_the_chip[::-1] if one.pk in is_over], until)
    shown = [*coming, *part.shown]
    is_first_page = with_calls and show == OPEN and not tidy(search)
    calls = calls_due(business, branch, now) if is_first_page else []

    sums = sums_of(business, branch, [*shown, *(call.booking for call in calls)])
    statuses = shown_statuses(business, branch, shown, now, with_money=with_money)
    rows = {one.pk: BookingRow(one, statuses[one.pk], *sums[one.pk]) for one in shown}
    today = timezone.localdate(now)
    return BookingList(
        booked=sum(booking.status == Status.BOOKED for booking in every),
        waiting=sum(is_waiting(booking, now) for booking in every),
        booking_count=len(every),
        search=tidy(search),
        chips=[
            Chip(str(key), str(name), len(under(key, found)), lit=key == show)
            for key, name in SHOWN.items()
        ],
        calls=[
            Call(call, (today - call.call_on).days, rent=sums[call.booking_id].rent)
            for call in calls
        ],
        months=[
            *_months(rows, coming),
            *_months(rows, part.shown, date_passed=show not in OVER),
        ],
        over=part,
        found_elsewhere=0 if shown else len(found),
    )


def bookings_of_customer(business, branch, customer, *, now, with_money=False):
    """Every estimate and booking of a customer, by month, the newest first (CUST-6)."""
    theirs = list(
        _bookings(business, branch).filter(customer=customer).order_by("-first_day", "-number")
    )
    sums = sums_of(business, branch, theirs)
    statuses = shown_statuses(business, branch, theirs, now, with_money=with_money)
    rows = {one.pk: BookingRow(one, statuses[one.pk], *sums[one.pk]) for one in theirs}
    return _months(rows, theirs)


def how_many_bookings(business, branch):
    """How many estimates and bookings each customer has, by the customer's key. A cancelled one
    does not count."""
    bookings = Booking.objects.for_business(business).for_branch(branch)
    return Counter(bookings.exclude(status=Status.CANCELLED).values_list("customer_id", flat=True))


def owed_by_customers(business, branch):
    """What each customer still owes over all their final bills, by the customer's key (CUST-6).
    Money to give back on another booking is not taken off: it waits until somebody moves it."""
    bookings = Booking.objects.for_business(business).for_branch(branch)
    billed = list(bookings.filter(status=Status.BILLED).only("status", "customer"))
    balances = balances_of(business, branch, billed)
    owed = defaultdict(Decimal)
    for booking in billed:
        owed[booking.customer_id] += max(balances.get(booking.pk, Decimal(0)), Decimal(0))
    return owed


def _has_passed(booking, now):
    return booking.status == Status.ESTIMATE and booking.date_has_passed(now)


def is_waiting(booking, now):
    """Whether this is an estimate that can still get its answer (FOLLOW-5)."""
    return booking.status == Status.ESTIMATE and not booking.date_has_passed(now)


def _is_open(booking, now):
    """Whether something is still to do about it. An estimate whose date has passed is open no
    more (FOLLOW-5)."""
    return booking.status in (*HOLDING, Status.BACK) or is_waiting(booking, now)


def _is_found(booking, words):
    """Whether every typed word is in its number, its event, its place or its customer, however a
    phone number was typed."""
    customer, venue = booking.customer, booking.venue
    names = [str(booking.number), booking.event, customer.name, customer.place]
    if venue:
        names += [venue.name, venue.town]
    return is_found(words, names, customer.phone)


def _months(rows, bookings, *, date_passed=False):
    """Bookings in this order as one card for each month."""
    by_month = groupby(bookings, key=lambda booking: booking.first_day.replace(day=1))
    return [
        Month(first, [rows[booking.pk] for booking in of_it], date_passed)
        for first, of_it in by_month
    ]


class Sums(NamedTuple):
    pieces: int
    rent: Decimal


def sums_of(business, branch, bookings):
    """The pieces and the rent of each booking, its borrowed items too, by its key. PostgreSQL adds
    them up, because a list has many lines; a test holds that they equal the booking's page. The
    app `bills` asks here for the rent too."""
    pieces, rent = Counter(), defaultdict(Decimal)
    keys = [booking.pk for booking in bookings]
    for lines in (
        BookingLine.objects.for_business(business).for_branch(branch),
        BorrowedItem.objects.for_business(business).for_branch(branch),
    ):
        of_each = (
            lines.filter(booking__in=keys)
            .values_list("booking")
            .annotate(count=Sum("pieces"), amount=Sum(F("pieces") * F("rent")))
        )
        for key, count, amount in of_each:
            pieces[key] += count
            rent[key] += amount
    return {key: Sums(pieces[key], rent[key]) for key in keys}


class Earned(NamedTuple):
    """What one item earned on some bookings, and to how many of them it went."""

    item: Item
    events: int
    rent: Decimal


def items_that_earn(business, branch, bookings, *, most):
    """The items with the highest rent on these bookings, the highest first, at most this many
    (OVER-4). What was borrowed is no item of the business, so it is not among them (BORROW-2)."""
    lines = BookingLine.objects.for_business(business).for_branch(branch)
    earned = list(
        lines.filter(booking__in=[booking.pk for booking in bookings], pieces__gt=0)
        .values_list("item")
        .annotate(events=Count("pk"), earned=Sum(F("pieces") * F("rent")))
        .order_by("-earned", Lower("item__name"))[:most]
    )
    items = items_by_key(business, [key for key, _events, _rent in earned])
    return [Earned(items[key], events, rent) for key, events, rent in earned]


# ---------------------------------------------------------------------------
# The page of one


@dataclass(frozen=True)
class Step:
    """One step of a booking, from the estimate to the last payment."""

    name: str
    #: done, now, next, or nothing yet.
    state: str
    #: The row that says who took this step and when. None when it is still to come, or was never
    #: taken on its own, like the estimate of what was booked on the first call (BOOK-13).
    change: StatusChange | None = None
    #: When it is due, while it is still to come.
    expected: datetime | None = None


#: The steps, in their order, each with its word on the page.
STEPS = {
    Status.ESTIMATE: Status.ESTIMATE.label,
    Status.BOOKED: Status.BOOKED.label,
    Status.OUT: Status.OUT.label,
    Status.BACK: Status.BACK.label,
    Status.BILLED: gettext_lazy("Final bill"),
}


class Blocked:
    """Why an estimate cannot be booked as it is now (BOOK-12)."""

    NO_VENUE = "no_venue"
    DAY_PASSED = "day_passed"
    BACK_PASSED = "back_passed"
    #: Pieces are short, or only wait for a load that was due back earlier today.
    SHORT = "short"
    DUE_TODAY = "due_today"


@dataclass(frozen=True)
class BookingPage:
    """Everything the page of one estimate or booking shows."""

    booking: Booking
    status: ShownStatus
    #: Empty on a cancelled one, which has `cancelled` instead: the row that says why.
    steps: list
    cancelled: StatusChange | None
    look: BookingLook
    #: Each category with its lines, in the order of every list.
    groups: list
    borrowed: list
    #: The open follow-up of an estimate, with what the customer said the last time.
    follow_up: FollowUp | None
    #: One of Blocked, or nothing when it can be booked now. Only of an estimate.
    blocked: str
    #: None for a role that sees no money (ROLE-18).
    money: RentAndCost | None
    changes: list
    #: Still an estimate, or cancelled before anybody booked it: the page calls it that.
    was_never_booked: bool

    @property
    def pieces(self):
        """What the load holds: the pieces of its items, and the borrowed ones."""
        return sum(one.line.pieces for one in self.look.lines) + sum(
            one.pieces for one in self.borrowed
        )

    @property
    def item_count(self):
        return len(self.look.lines) + len(self.borrowed)


def never_booked(business, branch, bookings):
    """The keys of those that are an estimate, or were cancelled as one: a page still calls them
    that (BOOK-22)."""
    estimates = {one.pk for one in bookings if one.status == Status.ESTIMATE}
    cancelled = {one.pk for one in bookings if one.status == Status.CANCELLED}
    if cancelled:
        changes = StatusChange.objects.for_business(business).for_branch(branch)
        was_booked = changes.filter(booking__in=cancelled, status=Status.BOOKED)
        cancelled -= set(was_booked.values_list("booking", flat=True))
    return estimates | cancelled


def booking_page(business, branch, key, *, now, with_money=False):
    """One estimate or booking. `with_money` is True only for a role that sees its money (ROLE-18):
    without it, no sum is worked out and no change of a rent is read."""
    booking = find_booking(business, branch, key)
    look = look_at_bookings(business, branch, [booking], now)[booking.pk]
    borrowed = borrowed_of(business, branch, booking)
    taken = _steps_taken(business, branch, booking)
    is_cancelled = booking.status == Status.CANCELLED
    # An estimate whose date has passed goes nowhere, so nothing of it is expected.
    due = {} if _has_passed(booking, now) else _due(booking)
    balance = balances_of(business, branch, [booking]).get(booking.pk) if with_money else None
    is_paid = balance is not None and balance <= 0
    return BookingPage(
        booking=booking,
        status=shown_status(booking, now, with_money=with_money, balance=balance),
        steps=(
            []
            if is_cancelled
            else _steps_of(booking, taken, due, with_money=with_money, is_paid=is_paid)
        ),
        cancelled=taken.get(Status.CANCELLED),
        look=look,
        groups=_by_category(look.lines, lambda one: one.line),
        borrowed=borrowed,
        follow_up=_follow_ups(business, branch).filter(booking=booking, done_at=None).first(),
        blocked=_blocked(booking, look, now) if booking.status == Status.ESTIMATE else "",
        money=rent_and_cost([one.line for one in look.lines], borrowed) if with_money else None,
        changes=booking_changes(business, branch, booking, with_money=with_money),
        was_never_booked=booking.pk in never_booked(business, branch, [booking]),
    )


def when_it_became(business, branch, status):
    """The last time that a booking became this, as a part of a query of bookings.

    Of Back it is the first time: that day the load was counted, and it never leaves again. A later
    one says that a final bill was cancelled (BILL-13)."""
    changes = StatusChange.objects.for_business(business).for_branch(branch)
    of_it = changes.filter(booking=OuterRef("pk"), status=status)
    order = "made_at" if status == Status.BACK else "-made_at"
    return Subquery(of_it.order_by(order).values("made_at")[:1])


def when_it_was_made(business, branch, booking):
    """The moment it was saved first, as an estimate or as a booking at once."""
    changes = StatusChange.objects.for_business(business).for_branch(branch)
    return changes.filter(booking=booking).earliest("made_at").made_at


def _by_category(rows, line_of):
    """Rows in the order of lines_of(), as each category with its own."""
    by_category = groupby(rows, key=lambda row: line_of(row).item.category)
    return [(category, list(of_it)) for category, of_it in by_category]


def _steps_taken(business, branch, booking):
    """The newest row of each status the booking has had: a load marked Out by mistake and undone
    is Booked again. Of Back the first one, as in when_it_became()."""
    changes = StatusChange.objects.for_business(business).for_branch(branch)
    rows = changes.filter(booking=booking).select_related("made_by").order_by("made_at", "pk")
    taken = {}
    for row in rows:
        if row.status != Status.BACK or row.status not in taken:
            taken[row.status] = row
    return taken


def _due(booking):
    """When the steps that have a time are due."""
    return {Status.OUT: booking.loading_at, Status.BACK: booking.back_at}


def _steps_of(booking, taken, due, *, with_money, is_paid):
    order = list(STEPS)
    # Paid is the step after the last one that is saved.
    here = len(order) if is_paid else order.index(booking.status)
    steps = [
        Step(
            str(STEPS[status]),
            _state_of(place, here),
            change=taken.get(status) if place <= here else None,
            expected=due.get(status) if place > here else None,
        )
        for place, status in enumerate(order)
    ]
    if not with_money:
        # The bill and whether it is paid are money (ROLE-18).
        return steps[: order.index(Status.BILLED)]
    return [*steps, Step(_("Paid"), _state_of(len(order), here))]


def _state_of(place, here):
    if place < here:
        return "done"
    return {here: "now", here + 1: "next"}.get(place, "")


def _blocked(booking, look, now):
    """What stands in the way of making this estimate a booking, the first thing to put right
    first. Only for the page: the save looks for itself (make_it_a_booking())."""
    if booking.date_has_passed(now):
        return Blocked.DAY_PASSED
    if booking.back_at <= now:
        return Blocked.BACK_PASSED
    if booking.venue is None:
        return Blocked.NO_VENUE
    if any(one.short_in_red for one in look.lines):
        return Blocked.SHORT
    return Blocked.DUE_TODAY if look.short else ""


# ---------------------------------------------------------------------------
# Its paper


@dataclass(frozen=True)
class EstimatePaper:
    """Everything the estimate's paper prints (PAPER-10), for its page and its file alike
    (PAPER-1). It goes to the customer, so it holds no cost of ours (BORROW-6)."""

    booking: Booking
    #: The day it is made: its figures are those of now.
    day: date
    details: BusinessDetails
    #: Each category with its lines, in the order of every list.
    groups: list
    borrowed: list
    rent: Decimal

    @property
    def file_name(self):
        # In plain letters whatever the language of the page (PAPER-7), so not translated.
        return named_file([self.booking.customer.name], f"Estimate {self.booking.number}")


def estimate_paper(business, branch, booking, *, now):
    """The paper of an estimate, from the same lines and the same sum as its page."""
    lines = lines_of(business, branch, [booking])
    borrowed = borrowed_of(business, branch, booking)
    return EstimatePaper(
        booking=booking,
        day=timezone.localdate(now),
        details=details_of(business),
        groups=_by_category(lines, lambda line: line),
        borrowed=borrowed,
        rent=rent_and_cost(lines, borrowed).rent,
    )


# ---------------------------------------------------------------------------
# A copy, the calls, and the changes


def to_copy(business, branch, key):
    """What a new estimate made from an earlier one opens with: its customer, its items and what
    was borrowed (BOOK-10). The day and the rest are typed again, and the rents are today's. An
    earlier one can be copied whatever became of it (BOOK-22)."""
    booking = find_booking(business, branch, key)
    return {
        "customer": booking.customer,
        "pieces": {line.item_id: line.pieces for line in lines_of(business, branch, [booking])},
        "borrowed": [
            {box: getattr(one, box) for box in ("name", "lender", "pieces", "rent", "cost")}
            for one in borrowed_of(business, branch, booking)
        ],
    }


def calls_due(business, branch, now):
    """The follow-ups due today or earlier, the oldest first (FOLLOW-3), each with what the
    customer said the last time (`last_said`). An estimate whose date has passed is called about
    no more (FOLLOW-5)."""
    today = timezone.localdate(now)
    due = _follow_ups(business, branch).filter(
        done_at=None,
        call_on__lte=today,
        booking__status=Status.ESTIMATE,
        booking__first_day__gte=today,
    )
    return list(due.select_related("booking__customer").order_by("call_on", "booking__number"))


def _follow_ups(business, branch):
    """The follow-ups, each with what the customer said on the last call that was made
    (`last_said`)."""
    follow_ups = FollowUp.objects.for_business(business).for_branch(branch)
    calls_made = follow_ups.filter(booking=OuterRef("booking"), done_at__isnull=False)
    return follow_ups.annotate(
        last_said=Subquery(calls_made.order_by("-done_at").values("said")[:1])
    )


def saved_follow_up(business, branch, booking, key):
    """The follow-up of this booking that a form already made, or None (docs/ARCHITECTURE.md,
    Saving once)."""
    return _follow_ups(business, branch).filter(booking=booking, pk=key).first()


def booking_changes(business, branch, booking, *, with_money):
    """Every change to a saved booking, the newest save first, and what one save changed in the
    order of the form (BOOK-17). `with_money` is True only for a role that sees its money
    (ROLE-18): without it, no rent and no cost is read."""
    changes = (
        BookingChange.objects.for_business(business)
        .for_branch(branch)
        .filter(booking=booking)
        .select_related("item", "borrowed", "made_by")
        .defer("item__purchase_price")
    )
    if not with_money:
        changes = changes.exclude(what__in=ABOUT_MONEY).defer("borrowed__rent", "borrowed__cost")
    return list(changes.order_by("-made_at", "pk"))


# ---------------------------------------------------------------------------
# The venues


def venues_for(business, customer=None):
    """The venues to pick from on a booking of this customer: every hall and place, and their own
    homes, never another customer's (VENUE-2). With no customer yet, no home at all."""
    theirs = Q(customer=None)
    if customer is not None:
        theirs |= Q(customer=customer)
    venues = Venue.objects.for_business(business).filter(theirs)
    return venues.order_by(Lower("name"), Lower("town"), "pk")


def venues_to_pick(business, customer, search):
    """The venues of venues_for() that match a search. None until something is typed."""
    words = words_of(search)
    if not words:
        return []
    return [
        venue
        for venue in venues_for(business, customer)
        if is_found(words, (venue.name, venue.town))
    ]


def same_venue(venue):
    """The other venue with this one's name and town, or None: a hall of the business, or a home
    of the same customer (VENUE-1)."""
    others = Venue.objects.for_business(venue.business).exclude(pk=venue.pk)
    return (
        others.filter(customer=venue.customer)
        .alias(name_as_compared=one_spelling("name"), town_as_compared=one_spelling("town"))
        .filter(
            name_as_compared=Lower(Value(venue.name)), town_as_compared=Lower(Value(venue.town))
        )
        .first()
    )
