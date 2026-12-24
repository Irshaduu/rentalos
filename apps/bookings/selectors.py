"""Reading the bookings: how their pieces stand, the calls that are due, what changed, and the
venues (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md and docs/rules/availability.md.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import OuterRef, Q, Subquery, Value
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from django.utils import timezone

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
    Venue,
)
from apps.core.text import one_spelling
from apps.stock.availability import TripLook, look_at_trip
from apps.stock.holds import holds_of
from apps.stock.selectors import pieces_owned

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
    return get_object_or_404(_bookings(business, branch), pk=key)


def saved_booking(business, branch, key):
    """The booking this form already made, or None (docs/ARCHITECTURE.md, Saving once)."""
    return _bookings(business, branch).filter(pk=key).first()


def lines_of(business, branch, bookings):
    """The lines of these bookings, in the order of every list and of the Loading Sheet: the
    categories in theirs, then the items by name. One taken off is on none of them (BOOK-18).
    Never with a purchase price (STOCK-15)."""
    return list(
        BookingLine.objects.for_business(business)
        .for_branch(branch)
        .filter(booking__in=bookings, pieces__gt=0)
        .select_related("item__category")
        .defer("item__purchase_price")
        .order_by("item__category__place", Lower("item__name"), "item_id")
    )


def borrowed_of(business, branch, booking):
    """What was borrowed for a booking, in the order it was added (BORROW-1)."""
    borrowed = BorrowedItem.objects.for_business(business).for_branch(branch)
    return list(borrowed.filter(booking=booking, pieces__gt=0).order_by("pk"))


# ---------------------------------------------------------------------------
# How its pieces stand


@dataclass(frozen=True)
class LineLook:
    """A line of a booking, and how its item stands over the booking's own trip."""

    line: BookingLine
    look: TripLook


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
            booking.loading_at,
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


def _not_said_yet(hands, lines):
    """The hand-overs without those from a load of today that a short line names (AVAIL-19). That
    one counts the busiest moment of the trip, and a hand-over only the order of the loads, so
    together they could give two numbers for one load."""
    said = {(one.line.item_id, load.hold.booking) for one in lines for load in one.look.due_today}
    return [hand for hand in hands if (hand.item, hand.given_by.booking) not in said]


def look_at_items(business, branch, pieces, *, loading_at, back_at, now, booking=None):
    """How each item stands over a trip that is still being typed (BOOK-8), by its key. `pieces` is
    how many of each item the trip needs, by the item. The save counts in the same way.

    `booking` is the key of the booking being changed, whose own pieces are left out.
    """
    owned, holds = _counted(business, branch, pieces, now)
    return {
        item.pk: look_at_trip(
            owned[item.pk], holds[item.pk], needed, loading_at, back_at, now, booking=booking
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
    cost: Decimal
    #: The borrowed items whose cost is not known yet, so it is in no sum.
    cost_not_known: list

    @property
    def left(self):
        return self.rent - self.cost


def rent_and_cost(lines, borrowed):
    """Added up from the lines and the borrowed items of one booking."""
    return RentAndCost(
        rent=sum((line.amount for line in [*lines, *borrowed]), Decimal("0")),
        cost=sum((one.pieces * one.cost for one in borrowed if one.cost is not None), Decimal("0")),
        cost_not_known=[one for one in borrowed if one.cost is None],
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
    follow_ups = FollowUp.objects.for_business(business).for_branch(branch)
    calls_made = follow_ups.filter(booking=OuterRef("booking"), done_at__isnull=False)
    return list(
        follow_ups.filter(
            done_at=None,
            call_on__lte=today,
            booking__status=Status.ESTIMATE,
            booking__first_day__gte=today,
        )
        .select_related("booking__customer")
        .annotate(last_said=Subquery(calls_made.order_by("-done_at").values("said")[:1]))
        .order_by("call_on", "booking__number")
    )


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
