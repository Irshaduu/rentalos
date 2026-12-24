"""The made-up bookings of the command `demo` (commands/demo.py): what they are, and how they are
made.

BOOKINGS says what each one is, with every day counted from today: -3 is three days ago. Each thing
that happened to one is a step with its own moment, and the steps of all of them are done in the
order of those moments, through the services that the pages use, each with the `now` of its moment.
So every rule held when it was done, and a later number is never older. Every step but the last one
is on a day before today, so the command works at any time of the day.

To add to them: a field of MadeUp says what happened, steps_of() says when, and a method of
MadeUpWork does it.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import Decimal
from functools import partial
from operator import itemgetter
from typing import NamedTuple

from django.utils import timezone

from apps.bookings.models import WhyCancelled
from apps.bookings.selectors import find_booking, waiting_load
from apps.bookings.services import (
    Edit,
    add_venue,
    call_again,
    cancel_booking,
    change_booking,
    keep_sent_day,
    make_estimate,
    make_it_a_booking,
    save_map_link,
)
from apps.customers.models import Customer
from apps.godown.selectors import Counted, load_to_count
from apps.godown.services import check_return, mark_out
from apps.stock.models import Item, Why
from apps.stock.services import change_count
from apps.users.models import Role

#: The clock of a made-up day, in the order of its work.
MADE = time(10, 20)
SENT = time(11, 5)
CALLED = time(12, 10)
BOOKED = time(16, 40)
CANCELLED = time(17, 30)
CHANGED = time(19, 10)
#: A load leaves a little after its loading time, and is counted a while after it is back.
UNTIL_IT_LEFT = timedelta(minutes=15)
UNTIL_COUNTED = timedelta(minutes=40)
LOADING_BEFORE_SETUP = timedelta(hours=2)

#: Each with its town and its map link. The links lead to places in the open sea, so to nobody.
VENUES = (
    ("Town Hall", "Sample Town", "https://www.google.com/maps/search/?api=1&query=0,0"),
    ("Community Hall", "Sample Town", "https://www.google.com/maps/search/?api=1&query=0,1"),
    ("Convention Centre", "Hill Town", "https://www.google.com/maps/search/?api=1&query=0,2"),
    ("Riverside Hall", "River Town", "https://www.google.com/maps/search/?api=1&query=0,3"),
    # Nobody has sent its link yet, so its bookings ask for one.
    ("Lake View Hall", "Lake Town", ""),
)
#: The customer's own home: offered on her bookings only (VENUE-2).
HOME_OF = "Meera"
HOME = ("Family home", "Hill Town")

#: What usually goes to an event, by the name of the item.
WEDDING = {
    "Buffet counter, gold frame, 6 ft": 8,
    "Welcome drink counter, round front": 1,
    "Chafing dish, gold, 8 litre": 14,
    "Juice dispenser, 8 litre, single": 4,
    "Table cloth, round, white, 5 ft table": 25,
    "Counter frill, gold satin, 15 ft": 16,
    "Chair cover, white": 200,
    "Chair bow, gold": 200,
    "Brass uruli, 12 inch": 6,
    "Brass lamp (nilavilakku), 4 ft": 2,
}
LUNCH = {
    "Buffet counter, steel, 6 ft": 4,
    "Chafing dish, steel, 8 litre": 12,
    "Rice tray, steel, oval, large": 14,
    "Serving bucket, steel, 5 litre": 16,
    "Serving spoon, steel, long": 40,
    "Water jug, steel, 2 litre": 20,
    "Table cloth, white, 6 ft table": 30,
    "Counter frill, white, 15 ft": 8,
}
TEA = {
    "Tea and coffee counter, 4 ft": 1,
    "Folding table, 6 x 2 ft": 4,
    "Tea urn, steel, 20 litre": 2,
    "Water jug, steel, 2 litre": 10,
    "Table cloth, white, 6 ft table": 8,
}

#: Six are owned. One event needs all of them, and then two break (STOCK-10, AVAIL-17).
CORNER = "Buffet counter, corner piece"
CORNERS_BROKEN = 2


class Borrowed(NamedTuple):
    name: str
    lender: str
    pieces: int
    rent: int
    #: None while nobody knows it yet.
    cost: int | None


class Call(NamedTuple):
    """A call to the customer about an estimate, and the day of the next one."""

    on: int
    said: str
    again: int


class Change(NamedTuple):
    """What the Owner changed on a saved booking: its details, and the new count of an item."""

    on: int
    details: Mapping = {}
    pieces: Mapping = {}


class Cancel(NamedTuple):
    on: int
    why: WhyCancelled
    note: str = ""


@dataclass(frozen=True, kw_only=True)
class MadeUp:
    """One made-up estimate or booking, and what happened to it. Every day is counted from today."""

    customer: str
    event: str
    day: int
    #: How many days the event goes on.
    days: int = 1
    #: None while the customer has not said where.
    venue: str | None
    pieces: Mapping
    #: The clock when it is loaded, on the day before the event, and when it is due back, on the
    #: day after it.
    loads: time = time(14)
    back: time = time(11)

    #: The day the estimate was made, and the day the customer said yes. On the same day it was a
    #: booking at once. None for one that is still an estimate, or never became more.
    made: int
    booked: int | None = None
    #: Whether the estimate went to the customer, on the day it was made.
    sent: bool = False
    call: Call | None = None
    change: Change | None = None
    cancel: Cancel | None = None

    borrowed: tuple = ()
    #: The event's other details, as on the form.
    details: Mapping = field(default_factory=dict)

    #: A load leaves and is counted by itself, when its time is before today. But for these two.
    nobody_marked_it_out: bool = False
    is_late: bool = False

    @property
    def last_day(self):
        return self.day + self.days - 1

    @property
    def loading_day(self):
        return self.day - 1

    @property
    def back_day(self):
        return self.last_day + 1

    @property
    def has_left(self):
        goes = self.booked is not None and self.cancel is None
        return goes and self.loading_day < 0 and not self.nobody_marked_it_out

    @property
    def is_counted(self):
        return self.has_left and self.back_day < 0 and not self.is_late


#: In the order of their events.
BOOKINGS = (
    # Over, and everything came back.
    MadeUp(
        customer="Royal Feast Caterers",
        event="Wedding",
        day=-19,
        venue="Town Hall",
        pieces=WEDDING | {"Brass uruli, 24 inch": 2},
        made=-30,
        booked=-27,
        sent=True,
        details={"site_manager": "Vinod", "service_staff": 8},
    ),
    MadeUp(
        customer="Golden Fork Caterers",
        event="Company lunch",
        day=-16,
        venue="Convention Centre",
        pieces=LUNCH,
        loads=time(16),
        made=-24,
        booked=-24,
        details={"site_manager": "Anand", "service_staff": 4},
    ),
    MadeUp(
        customer="Pearl Events",
        event="Reception",
        day=-13,
        venue="Community Hall",
        pieces=WEDDING | {"Dessert counter, 3 steps": 2},
        made=-26,
        booked=-22,
        sent=True,
        details={"site_manager": "Biju", "service_staff": 10},
    ),
    MadeUp(
        customer="Green Leaf Events",
        event="Food festival",
        day=-9,
        days=2,
        venue="Lake View Hall",
        pieces=LUNCH | {"Live counter with roof, 6 ft": 3, "Tea urn, steel, 20 litre": 2},
        made=-21,
        booked=-19,
        sent=True,
        details={"site_manager": "Vinod", "service_staff": 6},
    ),
    MadeUp(
        customer="Pearl Events",
        event="Wedding reception",
        day=-6,
        venue="Town Hall",
        pieces=WEDDING,
        made=-20,
        booked=-17,
        sent=True,
        details={"site_manager": "Anand", "service_staff": 8},
    ),
    MadeUp(
        # What was borrowed for it still waits to go back to its owner (BORROW-4).
        customer="Crescent Event Management",
        event="Nikah",
        day=-2,
        venue="Riverside Hall",
        pieces=LUNCH | {"Brass kindi": 8},
        made=-13,
        booked=-11,
        sent=True,
        borrowed=(Borrowed("Rose water sprinkler, silver", "Hill Town Rentals", 4, 150, 100),),
        details={"site_manager": "Biju", "service_staff": 5},
    ),
    # An estimate that came to nothing: its day passed.
    MadeUp(
        customer="Royal Feast Caterers",
        event="Engagement",
        day=-5,
        venue="Community Hall",
        pieces=LUNCH,
        made=-16,
        sent=True,
        call=Call(-14, "The family still talks about it.", -8),
    ),
    # Out now.
    MadeUp(
        # Due back two days ago. An event three days from now needs its dishes.
        customer="Golden Fork Caterers",
        event="Wedding",
        day=-3,
        venue="Convention Centre",
        pieces={
            "Brass chafing dish, hanging lid, 8 litre": 10,
            "Chafing dish, round roll top, 6 litre": 10,
            "Copper serving pot with lid, 5 litre": 12,
            "Table runner, kasavu border": 30,
        },
        made=-15,
        booked=-12,
        sent=True,
        is_late=True,
        details={"site_manager": "Vinod", "service_staff": 6},
    ),
    MadeUp(
        # Due back today. It has both ice cream counters, so none is left until then.
        customer="Royal Feast Caterers",
        event="Birthday party",
        day=-1,
        venue="Community Hall",
        pieces=TEA
        | {
            "Dessert counter, 3 steps": 2,
            "Ice cream counter, wooden cart": 2,
            "Napkin, maroon, 18 inch": 60,
        },
        made=-9,
        booked=-9,
        details={"site_manager": "Anand"},
    ),
    MadeUp(
        # Over several days.
        customer="Green Leaf Events",
        event="Flower show",
        day=-1,
        days=3,
        venue="Lake View Hall",
        pieces=TEA
        | {
            "Folding table, 6 x 2 ft": 24,
            "Plate stand, 2 shelf": 4,
            "Insulated food box, 20 litre": 6,
        },
        loads=time(9, 30),
        back=time(17),
        made=-18,
        booked=-14,
        sent=True,
        details={"site_manager": "Vinod", "note": "Loads at the side gate."},
    ),
    MadeUp(
        # Today. More pieces were asked for in the evening, so a second trip waits (GODOWN-11).
        customer="Pearl Events",
        event="Wedding reception",
        day=0,
        venue="Town Hall",
        pieces=WEDDING | {"Live counter with roof, 6 ft": 4},
        made=-14,
        booked=-10,
        sent=True,
        change=Change(-1, pieces={"Folding table, 6 x 2 ft": 6, "Chair cover, white": 230}),
        details={
            "site_manager": "Biju",
            "service_staff": 10,
            "contact_name": "Suresh",
            "contact_phone": "+919000000021",
        },
    ),
    MadeUp(
        # Today too, and nobody marked its load Out.
        customer="Crescent Event Management",
        event="Office opening",
        day=0,
        venue="Riverside Hall",
        pieces=TEA,
        loads=time(17),
        made=-6,
        booked=-6,
        nobody_marked_it_out=True,
        details={"site_manager": "Anand"},
    ),
    # To come, in the next two weeks.
    MadeUp(
        # It loads today, and nobody has said who goes with it.
        customer="Royal Feast Caterers",
        event="Company lunch",
        day=1,
        venue="Community Hall",
        pieces=LUNCH,
        loads=time(15),
        made=-7,
        booked=-5,
        sent=True,
        details={"service_staff": 4},
    ),
    MadeUp(
        # A hand-over: two of its live counters come back from today's event first (AVAIL-18).
        customer="Golden Fork Caterers",
        event="Reception",
        day=2,
        venue="Convention Centre",
        pieces=LUNCH | {"Live counter with roof, 6 ft": 4, "Soup warmer, 10 litre": 4},
        made=-11,
        booked=-8,
        sent=True,
        details={"site_manager": "Vinod", "service_staff": 6},
    ),
    MadeUp(
        # It was booked before the load it waits for was late (AVAIL-19).
        customer="Crescent Event Management",
        event="Nikah",
        day=3,
        venue="Riverside Hall",
        pieces={
            "Brass chafing dish, hanging lid, 8 litre": 8,
            "Buffet counter, steel, 6 ft": 4,
            "Table cloth, white, 6 ft table": 20,
            "Brass kindi": 10,
        },
        loads=time(16),
        made=-10,
        booked=-8,
        sent=True,
        details={"site_manager": "Anand", "service_staff": 4},
    ),
    MadeUp(
        customer="Pearl Events",
        event="Wedding",
        day=4,
        venue="Town Hall",
        pieces=WEDDING | {"Nettipattam, showpiece, 4 ft": 2, "Brass para, large": 2},
        made=-17,
        booked=-13,
        sent=True,
        borrowed=(Borrowed("Chocolate fountain", "Hill Town Rentals", 1, 2500, 1500),),
        details={
            "site_manager": "Biju",
            "service_staff": 12,
            "contact_name": "Manoj",
            "contact_phone": "+919000000022",
            "note": "The lift is small. Bring the counters in by the stage door.",
        },
    ),
    MadeUp(
        # Changed since it was booked, so its page has changes to show (BOOK-17).
        customer="Royal Feast Caterers",
        event="Company dinner",
        day=5,
        venue="Community Hall",
        pieces=LUNCH | {"Soup warmer, 10 litre": 2},
        loads=time(12),
        made=-8,
        booked=-6,
        sent=True,
        change=Change(
            -2,
            details={"event": "Company dinner and awards", "service_staff": 8},
            pieces={"Chafing dish, steel, 8 litre": 18, "Soup warmer, 10 litre": 0},
        ),
        details={"site_manager": "Vinod", "service_staff": 5},
    ),
    MadeUp(
        # A direct party, at her own home.
        customer=HOME_OF,
        event="Housewarming",
        day=6,
        venue="Family home",
        pieces={
            "Folding table, 6 x 2 ft": 6,
            "Chafing dish, steel, 8 litre": 5,
            "Rice tray, steel, oval, large": 6,
            "Serving spoon, steel, long": 12,
            "Table cloth, white, 6 ft table": 6,
        },
        loads=time(10),
        made=-4,
        booked=-3,
        sent=True,
    ),
    MadeUp(
        # Every corner piece, until two of them broke: it is short in red (AVAIL-17).
        customer="Green Leaf Events",
        event="Wedding",
        day=8,
        venue="Lake View Hall",
        pieces=WEDDING | {CORNER: 6},
        made=-12,
        booked=-9,
        sent=True,
        details={"site_manager": "Anand", "service_staff": 10},
    ),
    MadeUp(
        customer="Crescent Event Management",
        event="Engagement",
        day=11,
        venue="Riverside Hall",
        pieces=LUNCH | {"Welcome drink counter, round front": 1},
        made=-5,
        booked=-5,
        details={"site_manager": "Biju", "service_staff": 4},
    ),
    MadeUp(
        # What this borrowed item costs us is not known yet.
        customer="Golden Fork Caterers",
        event="Cultural festival",
        day=13,
        days=2,
        venue="Convention Centre",
        pieces=LUNCH | {"Insulated food box, 20 litre": 10, "Folding table, 6 x 2 ft": 20},
        loads=time(9),
        made=-9,
        booked=-7,
        sent=True,
        borrowed=(Borrowed("Popcorn machine", "Lake Town Rentals", 2, 900, None),),
        details={"service_staff": 12},
    ),
    # Later than two weeks, so Home has a button for them.
    MadeUp(
        customer="Pearl Events",
        event="Reception",
        day=17,
        venue="Town Hall",
        pieces=WEDDING | {"Brass kindi": 12},
        made=-11,
        booked=-6,
        sent=True,
        details={"site_manager": "Vinod", "service_staff": 8},
    ),
    MadeUp(
        customer="Royal Feast Caterers",
        event="Wedding",
        day=20,
        venue="Community Hall",
        pieces=WEDDING | {"Brass uruli, 36 inch": 1, "Copper serving pot with lid, 5 litre": 10},
        made=-7,
        booked=-4,
        sent=True,
        details={"service_staff": 12},
    ),
    MadeUp(
        customer="Crescent Event Management",
        event="Annual day",
        day=24,
        venue="Riverside Hall",
        pieces=TEA | {"Chair cover, white": 150},
        made=-3,
        booked=-2,
        sent=True,
    ),
    MadeUp(
        customer="Golden Fork Caterers",
        event="Wedding",
        day=31,
        venue="Convention Centre",
        pieces=WEDDING,
        made=-8,
        booked=-1,
        sent=True,
    ),
    MadeUp(
        customer="Green Leaf Events",
        event="Reception",
        day=45,
        venue="Lake View Hall",
        pieces=WEDDING | {"Live counter with roof, 6 ft": 2},
        made=-2,
        booked=-2,
    ),
    # Estimates, with the next call today, two days ago, and later.
    MadeUp(
        customer="Royal Feast Caterers",
        event="Reception",
        day=12,
        venue="Town Hall",
        pieces=WEDDING,
        # Its first call comes by itself after two days (FOLLOW-1).
        made=-2,
        sent=True,
    ),
    MadeUp(
        customer="Crescent Event Management",
        event="Wedding",
        day=19,
        venue="Riverside Hall",
        pieces=WEDDING | {"Tea and coffee counter, 4 ft": 1},
        made=-8,
        sent=True,
        call=Call(-6, "Asked for a few days to decide.", -2),
    ),
    MadeUp(
        # Not sent yet, and nobody knows where it is.
        customer="Green Leaf Events",
        event="Birthday party",
        day=27,
        venue=None,
        pieces=TEA | {"Ice cream counter, wooden cart": 1},
        made=-1,
    ),
    MadeUp(
        customer=HOME_OF,
        event="Wedding at home",
        day=23,
        venue="Family home",
        pieces=LUNCH | {"Brass lamp (nilavilakku), 4 ft": 2, "Brass uruli, 12 inch": 4},
        made=-3,
        sent=True,
        call=Call(-1, "Her brother decides on the food first.", 2),
    ),
    MadeUp(
        # A copy of their reception of two weeks ago (BOOK-10).
        customer="Pearl Events",
        event="Reception",
        day=34,
        venue="Community Hall",
        pieces=WEDDING | {"Dessert counter, 3 steps": 2},
        made=-4,
        sent=True,
        call=Call(-2, "Waits until the hall says yes.", 5),
    ),
    # Cancelled: an estimate and a booking.
    MadeUp(
        customer="Golden Fork Caterers",
        event="Engagement",
        day=10,
        venue="Convention Centre",
        pieces=LUNCH,
        made=-12,
        sent=True,
        cancel=Cancel(-10, WhyCancelled.CHOSE_ANOTHER),
    ),
    MadeUp(
        customer="Green Leaf Events",
        event="Company dinner",
        day=15,
        venue="Lake View Hall",
        pieces=LUNCH,
        made=-14,
        booked=-11,
        sent=True,
        cancel=Cancel(-3, WhyCancelled.CALLED_OFF, "They hope to do it next year."),
    ),
)


def make_bookings(business, branch, by_role, now):
    """The made-up bookings, for a business that has its stock and its customers. `by_role` is a
    person of each role, by the role."""
    work = MadeUpWork(business, branch, by_role, now)
    work.add_venues()
    steps = [step for one in BOOKINGS for step in work.steps_of(one)]
    for moment, do in sorted(steps, key=itemgetter(0)):
        do(now=moment)
    work.break_corner_pieces()


class MadeUpWork:
    """The work of the office and the godown on the made-up bookings, each step by a person whose
    role may do it."""

    def __init__(self, business, branch, by_role, now):
        self.place = (business, branch)
        self.owner = by_role[Role.OWNER]
        self.office = by_role[Role.OFFICE_STAFF]
        self.godown = by_role[Role.GODOWN_MANAGER]
        self.today = timezone.localdate(now)
        self.items = {one.name: one for one in Item.objects.for_business(business)}
        self.customers = {one.name: one for one in Customer.objects.for_business(business)}
        self.venues = {None: None}

    def add_venues(self):
        business, _branch = self.place
        for name, town, link in VENUES:
            self.venues[name], _made = add_venue(business, uuid.uuid7(), name=name, town=town)
            if link:
                save_map_link(business, self.venues[name].pk, link)
        name, town = HOME
        self.venues[name], _made = add_venue(
            business, uuid.uuid7(), name=name, town=town, customer=self.customers[HOME_OF]
        )

    def day(self, days):
        return self.today + timedelta(days=days)

    def at(self, days, clock):
        return timezone.make_aware(datetime.combine(self.day(days), clock))

    def steps_of(self, one):
        """What happened to one booking: the moment of each step, and what does it."""
        key = uuid.uuid7()
        yield self.at(one.made, MADE), partial(self.make, one, key)
        if one.sent:
            yield self.at(one.made, SENT), partial(keep_sent_day, *self.place, key)
        if one.call:
            yield self.at(one.call.on, CALLED), partial(self.call, one.call, key)
        if one.booked is not None and one.booked != one.made:
            book = partial(make_it_a_booking, *self.place, key, self.office)
            yield self.at(one.booked, BOOKED), book
        if one.cancel:
            yield self.at(one.cancel.on, CANCELLED), partial(self.cancel, one.cancel, key)
        if one.change:
            yield self.at(one.change.on, CHANGED), partial(self.change, one, key)
        if one.has_left:
            left = self.at(one.loading_day, one.loads) + UNTIL_IT_LEFT
            yield left, partial(self.leave, key)
        if one.is_counted:
            counted = self.at(one.back_day, one.back) + UNTIL_COUNTED
            yield counted, partial(self.come_back, key)

    def make(self, one, key, *, now):
        loading_at = self.at(one.loading_day, one.loads)
        make_estimate(
            *self.place,
            key,
            self.office,
            customer=self.customers[one.customer],
            pieces={self.items[name].pk: count for name, count in one.pieces.items()},
            borrowed={uuid.uuid7(): boxes_of(borrowed) for borrowed in one.borrowed},
            booked=one.booked == one.made,
            event=one.event,
            first_day=self.day(one.day),
            last_day=self.day(one.last_day),
            venue=self.venues[one.venue],
            loading_at=loading_at,
            setup_at=loading_at + LOADING_BEFORE_SETUP,
            back_at=self.at(one.back_day, one.back),
            now=now,
            **one.details,
        )

    def call(self, call, key, *, now):
        call_again(
            *self.place,
            key,
            uuid.uuid7(),
            self.office,
            call_on=self.day(call.again),
            said=call.said,
            now=now,
        )

    def change(self, one, key, *, now):
        change_booking(
            *self.place,
            key,
            self.owner,
            changes=one.change.details,
            pieces={
                self.items[name].pk: Edit(was=one.pieces.get(name, 0), now=count)
                for name, count in one.change.pieces.items()
            },
            now=now,
        )

    def cancel(self, cancel, key, *, now):
        cancel_booking(*self.place, key, self.office, why=cancel.why, note=cancel.note, now=now)

    def leave(self, key, *, now):
        load = waiting_load(*self.place, find_booking(*self.place, key))
        mark_out(*self.place, key, self.godown, mark=load.mark, now=now)

    def come_back(self, key, *, now):
        """Every piece came back, and whole."""
        load = load_to_count(*self.place, find_booking(*self.place, key))
        counts = {
            part.pk: Counted(sent=part.pieces_out, back=part.pieces_out, broken=0)
            for part in load.parts
        }
        check_return(
            *self.place, key, uuid.uuid7(), self.godown, counts=counts, after=load.after, now=now
        )

    def break_corner_pieces(self):
        """Leaves one booking short, as only this can: no service books pieces that are not there.
        It is done now, with everything else as it stands today."""
        change_count(
            *self.place,
            uuid.uuid7(),
            self.godown,
            item=self.items[CORNER],
            pieces=CORNERS_BROKEN,
            why=Why.BROKEN,
            note="The tops cracked",
            warned=True,
        )


def boxes_of(borrowed):
    """A borrowed item as its form gives it."""
    return borrowed._asdict() | {
        "rent": Decimal(borrowed.rent),
        "cost": None if borrowed.cost is None else Decimal(borrowed.cost),
    }
