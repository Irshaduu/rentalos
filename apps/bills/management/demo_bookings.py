"""The made-up bookings of the command `demo` (commands/demo.py): what they are, and what happened
to them. How they are made: demo_work.py.

Every day is counted from today: -3 is three days ago. Only the past months are by the calendar
(PAST), because the Overview adds up by month. Every step is on a day before today, so the command
works at any time of the day.

To add to them: what happened to a booking stands in its `then`, each a small record with its day.
A new kind of step is such a record here, and a line in STEPS of demo_work.py.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, time
from typing import NamedTuple

from apps.bills.models import Charge, RoundTo, Way, WhyBillCancelled, WhyCorrected
from apps.bookings.models import WhyCancelled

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

BIRIYANI = {
    "Biriyani chembu, aluminium, 25 kg rice": 3,
    "Biriyani chembu, aluminium, 10 kg rice": 4,
    "Serving bucket, steel, 5 litre": 12,
    "Insulated food box, 20 litre": 4,
    "Rice tray, steel, oval, large": 10,
    "Folding table, 6 x 2 ft": 8,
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


# ---------------------------------------------------------------------------
# What can happen to a booking, each with its day


class Call(NamedTuple):
    """A call to the customer about an estimate, and in how many days the next one is."""

    on: int
    said: str
    next_in: int


class Change(NamedTuple):
    """What the Owner changed on a saved booking: its details, and the new count of an item."""

    on: int
    details: Mapping = {}
    pieces: Mapping = {}


class Cancel(NamedTuple):
    on: int
    why: WhyCancelled
    note: str = ""


class Printed(NamedTuple):
    """An early print of its Loading Sheet. One is printed just before each load leaves too."""

    on: int


class CameBack(NamedTuple):
    """Missing pieces that came back after the count."""

    on: int
    name: str
    whole: int
    broken: int = 0


class GaveBack(NamedTuple):
    """Pieces of a borrowed item that went back to their owner."""

    on: int
    name: str
    pieces: int


class Priced(NamedTuple):
    """What one missing or broken piece of a borrowed item costs."""

    on: int
    name: str
    price: int


class Charged(NamedTuple):
    """Extra charges that were known before the final bill."""

    on: int
    charges: Mapping


#: As an amount: whatever is still to pay at that moment.
REST = "the rest"


class Paid(NamedTuple):
    """Money received, by the way it was paid."""

    on: int
    parts: Mapping
    #: Of what was not paid in cash.
    reference: str = ""


class Corrected(NamedTuple):
    """The right payment in the place of the last one."""

    on: int
    parts: Mapping
    why: WhyCorrected


class Billed(NamedTuple):
    on: int
    charges: Mapping = {}
    discount: int = 0
    round_to: RoundTo = RoundTo.NONE


class BillCancelled(NamedTuple):
    on: int
    why: WhyBillCancelled
    note: str = ""


class Found(NamedTuple):
    """Charged pieces that were found after the final bill."""

    on: int
    name: str
    pieces: int


class Kept(NamedTuple):
    """Money of a cancelled booking that the business keeps."""

    on: int
    amount: int


class MoneyBack(NamedTuple):
    """Money that went back to the customer."""

    on: int
    way: Way
    amount: int


class Moved(NamedTuple):
    """Money that went on to another booking of the customer, by the name of its event."""

    on: int
    amount: int
    to: str


@dataclass(frozen=True, kw_only=True)
class MadeUp:
    """One made-up estimate or booking, and what happened to it."""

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

    borrowed: tuple = ()
    #: The event's other details, as on the form.
    details: Mapping = field(default_factory=dict)

    #: A load leaves and is counted by itself, when its time is before today. But for these two.
    nobody_marked_it_out: bool = False
    is_late: bool = False
    #: What did not come back whole when it was counted, by its name: how many were missing, and
    #: how many broken.
    gone: Mapping = field(default_factory=dict)
    #: Everything else that happened to it.
    then: tuple = ()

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
        is_cancelled = any(isinstance(step, Cancel) for step in self.then)
        goes = self.booked is not None and not is_cancelled
        return goes and self.loading_day < 0 and not self.nobody_marked_it_out

    @property
    def is_counted(self):
        return self.has_left and self.back_day < 0 and not self.is_late

    def moved(self, days):
        """The same story, this many days later."""
        return replace(
            self,
            day=self.day + days,
            made=self.made + days,
            booked=None if self.booked is None else self.booked + days,
            then=tuple(step._replace(on=step.on + days) for step in self.then),
        )


#: Around today, in the order of their events.
BOOKINGS = (
    # Over and counted. Most of them have their final bill.
    MadeUp(
        # Billed, and a part of it is still not paid, so long after the event (OVER-2).
        customer="Royal Feast Caterers",
        event="Wedding",
        day=-19,
        venue="Town Hall",
        pieces=WEDDING | {"Brass uruli, 24 inch": 2},
        made=-30,
        booked=-27,
        sent=True,
        details={"site_manager": "Vinod", "service_staff": 8},
        then=(
            Paid(-26, {Way.UPI: 10000}),
            Billed(
                -17,
                charges={Charge.TRANSPORT: 2500, Charge.LOADING: 1200, Charge.SERVICE_STAFF: 5600},
                round_to=RoundTo.DOWN,
            ),
            Paid(-12, {Way.CASH: 10000}),
        ),
    ),
    MadeUp(
        # Its missing buckets came back after the final bill. So that one was cancelled and made
        # again (BILL-13), and then paid in two ways at once (BILL-15).
        customer="Golden Fork Caterers",
        event="Company lunch",
        day=-16,
        venue="Convention Centre",
        pieces=LUNCH,
        loads=time(16),
        made=-24,
        booked=-24,
        details={"site_manager": "Anand", "service_staff": 4},
        gone={"Serving bucket, steel, 5 litre": (3, 0), "Rice tray, steel, oval, large": (0, 1)},
        then=(
            Billed(-14, charges={Charge.TRANSPORT: 1500, Charge.WASHING: 600}, discount=160),
            BillCancelled(-12, WhyBillCancelled.CAME_BACK, "The buckets were in their kitchen."),
            CameBack(-12, "Serving bucket, steel, 5 litre", whole=3),
            Billed(-12, discount=160),
            Paid(-11, {Way.CASH: 3000, Way.UPI: REST}),
        ),
    ),
    MadeUp(
        # Paid, after an amount was typed wrong (BILL-19). The uruli it was charged for was found
        # later (GODOWN-21).
        customer="Pearl Events",
        event="Reception",
        day=-13,
        venue="Community Hall",
        pieces=WEDDING | {"Dessert counter, 3 steps": 2},
        made=-26,
        booked=-22,
        sent=True,
        details={"site_manager": "Biju", "service_staff": 10},
        gone={"Brass uruli, 12 inch": (1, 0)},
        then=(
            Paid(-21, {Way.CHEQUE: 10000}, "000415"),
            Billed(
                -11,
                charges={Charge.TRANSPORT: 2500, Charge.SETUP: 1500, Charge.SERVICE_STAFF: 7000},
            ),
            Paid(-9, {Way.UPI: 26000}),
            Corrected(-8, {Way.UPI: 28000}, WhyCorrected.AMOUNT),
            Found(-5, "Brass uruli, 12 inch", 1),
        ),
    ),
    MadeUp(
        # All of it was paid before the event, and then the bill had a discount. So there is money
        # to give back (BILL-21).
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
        then=(
            Charged(-19, {Charge.TRANSPORT: 1500}),
            Paid(-18, {Way.BANK_TRANSFER: REST}),
            Billed(-6, discount=1660),
        ),
    ),
    MadeUp(
        # Counted, with some pieces gone. Each has its price, so the Missing & Damage bill can be
        # sent (GODOWN-22), and the final bill is next.
        customer="Pearl Events",
        event="Wedding reception",
        day=-6,
        venue="Town Hall",
        pieces=WEDDING,
        made=-20,
        booked=-17,
        sent=True,
        details={"site_manager": "Anand", "service_staff": 8},
        gone={
            "Chafing dish, gold, 8 litre": (0, 1),
            "Chair cover, white": (4, 2),
            "Brass uruli, 12 inch": (3, 0),
        },
        then=(
            Paid(-16, {Way.UPI: 15000}),
            Charged(-16, {Charge.TRANSPORT: 2000, Charge.SERVICE_STAFF: 5600}),
            CameBack(-3, "Brass uruli, 12 inch", whole=1, broken=1),
        ),
    ),
    MadeUp(
        # One of the borrowed pieces is missing, and nobody has typed what it costs, so no bill can
        # be made (GODOWN-23). The other three wait to go back to their owner (BORROW-4).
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
        gone={"Rose water sprinkler, silver": (1, 0)},
        then=(Paid(-10, {Way.CASH: 4000}),),
    ),
    # An estimate that came to nothing: its day passed, and what was paid on it waits (BILL-22).
    MadeUp(
        customer="Royal Feast Caterers",
        event="Engagement",
        day=-5,
        venue="Community Hall",
        pieces=LUNCH,
        made=-16,
        sent=True,
        then=(
            Call(-14, "The family still talks about it.", next_in=6),
            Paid(-12, {Way.UPI: 2000}),
        ),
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
        then=(Paid(-11, {Way.UPI: 8000}),),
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
        details={"site_manager": "Vinod", "for_godown": "Load at the side gate."},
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
        details={
            "site_manager": "Biju",
            "service_staff": 10,
            "contact_name": "Suresh",
            "contact_phone": "+919000000021",
        },
        then=(
            Paid(-9, {Way.BANK_TRANSFER: 12000}),
            Change(-1, pieces={"Folding table, 6 x 2 ft": 6, "Chair cover, white": 230}),
        ),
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
            "note": "They want the hall empty by 10 PM.",
            "for_godown": "The lift is small. Bring the counters in by the stage door.",
        },
        then=(
            Charged(-13, {Charge.TRANSPORT: 3000, Charge.SETUP: 2000}),
            Paid(-12, {Way.CASH: 5000, Way.UPI: 10000}),
        ),
    ),
    MadeUp(
        # Changed since it was booked, so its page has changes to show (BOOK-17). Its Loading Sheet
        # was printed before that, so it asks for a new print (GODOWN-5).
        customer="Royal Feast Caterers",
        event="Company dinner",
        day=5,
        venue="Community Hall",
        pieces=LUNCH | {"Soup warmer, 10 litre": 2},
        loads=time(12),
        made=-8,
        booked=-6,
        sent=True,
        details={"site_manager": "Vinod", "service_staff": 5},
        then=(
            Printed(-3),
            Change(
                -2,
                details={
                    "event": "Company dinner and awards",
                    "service_staff": 8,
                    "for_godown": "Bring the long table for the awards.",
                },
                pieces={"Chafing dish, steel, 8 litre": 18, "Soup warmer, 10 litre": 0},
            ),
        ),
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
        then=(Paid(-2, {Way.CASH: 1000}),),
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
        then=(Paid(-3, {Way.CHEQUE: 10000}, "000512"),),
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
        then=(Call(-6, "Asked for a few days to decide.", next_in=4),),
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
        then=(Call(-1, "Her brother decides on the food first.", next_in=3),),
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
        then=(Call(-2, "Waits until the hall says yes.", next_in=7),),
    ),
    # Cancelled: an estimate; a booking whose advance went on to the customer's next event; and one
    # whose advance still waits in Accounts (BILL-22).
    MadeUp(
        customer="Golden Fork Caterers",
        event="Engagement",
        day=10,
        venue="Convention Centre",
        pieces=LUNCH,
        made=-12,
        sent=True,
        then=(Cancel(-10, WhyCancelled.CHOSE_ANOTHER),),
    ),
    MadeUp(
        customer="Golden Fork Caterers",
        event="Product launch",
        day=9,
        venue="Convention Centre",
        pieces=TEA,
        made=-10,
        booked=-10,
        then=(
            Paid(-9, {Way.UPI: 3000}),
            Cancel(-6, WhyCancelled.CALLED_OFF),
            Moved(-5, 3000, to="Reception"),
        ),
    ),
    MadeUp(
        customer="Crescent Event Management",
        event="Company dinner",
        day=15,
        venue="Lake View Hall",
        pieces=LUNCH,
        made=-14,
        booked=-11,
        sent=True,
        then=(
            Paid(-10, {Way.UPI: 4000}),
            Cancel(-3, WhyCancelled.CALLED_OFF, "They hope to do it next year."),
        ),
    ),
)


def _past(customer, event, venue, pieces, *, months_ago, day, **more):
    """A finished booking of an earlier month, on this day of it. Its other days are counted from
    the event."""
    one = MadeUp(
        customer=customer,
        event=event,
        day=0,
        venue=venue,
        pieces=pieces,
        **{"made": -10, "booked": -10} | more,
    )
    return months_ago, day, one


#: The five months before this one. No event is later than the 21st and no step later than 6 days
#: after it, so all of it is over also on the first day of a month.
PAST = (
    _past(
        "Royal Feast Caterers",
        "Wedding reception",
        "Town Hall",
        WEDDING | {"Brass para, large": 2},
        months_ago=5,
        day=4,
        then=(
            Paid(-9, {Way.UPI: 10000}),
            Billed(2, charges={Charge.TRANSPORT: 2000, Charge.LOADING: 1000}),
            Paid(3, {Way.BANK_TRANSFER: REST}),
        ),
    ),
    _past(
        "Golden Fork Caterers",
        "Company lunch",
        "Convention Centre",
        BIRIYANI,
        months_ago=5,
        day=12,
        then=(Billed(2, charges={Charge.TRANSPORT: 1200}), Paid(2, {Way.CASH: REST})),
    ),
    _past(
        "Crescent Event Management",
        "Nikah",
        "Riverside Hall",
        LUNCH | {"Brass uruli, 24 inch": 2},
        months_ago=5,
        day=20,
        gone={"Water jug, steel, 2 litre": (2, 1)},
        then=(
            Billed(3, charges={Charge.WASHING: 500}, round_to=RoundTo.DOWN),
            Paid(5, {Way.UPI: REST}),
        ),
    ),
    _past(
        "Pearl Events",
        "Engagement",
        "Community Hall",
        LUNCH | {"Dessert counter, 3 steps": 2},
        months_ago=4,
        day=3,
        then=(Billed(2, charges={Charge.TRANSPORT: 1500}), Paid(4, {Way.UPI: REST})),
    ),
    _past(
        # The bank sent its first cheque back (BILL-19), and what was borrowed went back whole.
        "Golden Fork Caterers",
        "Wedding",
        "Convention Centre",
        WEDDING | {"Nettipattam, showpiece, 4 ft": 2},
        months_ago=4,
        day=11,
        borrowed=(Borrowed("Chocolate fountain", "Hill Town Rentals", 1, 2500, 1500),),
        then=(
            Paid(-8, {Way.CHEQUE: 15000}, "000318"),
            Corrected(-5, {}, WhyCorrected.CHEQUE_BACK),
            Paid(-4, {Way.BANK_TRANSFER: 15000}),
            GaveBack(1, "Chocolate fountain", 1),
            Billed(2, charges={Charge.TRANSPORT: 2500, Charge.SETUP: 1500}),
            Paid(4, {Way.UPI: REST}),
        ),
    ),
    _past(
        "Green Leaf Events",
        "Annual day",
        "Lake View Hall",
        TEA | {"Chair cover, white": 300, "Chair bow, gold": 300},
        months_ago=4,
        day=18,
        then=(Billed(2), Paid(2, {Way.CASH: 2000, Way.UPI: REST})),
    ),
    _past(
        # Called off: a part of its advance was kept, and the rest went back (BILL-22, BILL-23).
        "Royal Feast Caterers",
        "Company dinner",
        "Community Hall",
        LUNCH,
        months_ago=4,
        day=21,
        then=(
            Paid(-9, {Way.UPI: 8000}),
            Cancel(-4, WhyCancelled.CALLED_OFF),
            Kept(-3, 3000),
            MoneyBack(-3, Way.UPI, 5000),
        ),
    ),
    _past(
        # A borrowed piece never came back. It was charged at the price that its owner asked.
        "Crescent Event Management",
        "Reception",
        "Riverside Hall",
        WEDDING,
        months_ago=3,
        day=5,
        borrowed=(Borrowed("Popcorn machine", "Lake Town Rentals", 2, 900, 600),),
        gone={"Popcorn machine": (1, 0)},
        then=(
            Paid(-6, {Way.UPI: 10000}),
            GaveBack(1, "Popcorn machine", 1),
            Priced(2, "Popcorn machine", 8500),
            Billed(3, charges={Charge.TRANSPORT: 2200}),
            Paid(5, {Way.BANK_TRANSFER: REST}),
        ),
    ),
    _past(
        "Royal Feast Caterers",
        "Company lunch",
        "Community Hall",
        BIRIYANI | {"Soup warmer, 10 litre": 2},
        months_ago=3,
        day=14,
        then=(Billed(2, charges={Charge.TRANSPORT: 1200}), Paid(3, {Way.UPI: REST})),
    ),
    _past(
        "Pearl Events",
        "Wedding",
        "Town Hall",
        WEDDING | {"Live counter with roof, 6 ft": 3},
        months_ago=3,
        day=21,
        then=(
            Paid(-7, {Way.BANK_TRANSFER: 12000}),
            Billed(2, charges={Charge.TRANSPORT: 2500, Charge.SERVICE_STAFF: 5600}),
            Paid(4, {Way.CHEQUE: REST}, "000377"),
        ),
    ),
    _past(
        "Golden Fork Caterers",
        "Reception",
        "Convention Centre",
        WEDDING | {"Welcome drink counter, round front": 2},
        months_ago=2,
        day=4,
        then=(
            Paid(-5, {Way.UPI: 10000}),
            Billed(2, charges={Charge.TRANSPORT: 2500}, discount=500),
            Paid(5, {Way.UPI: REST}),
        ),
    ),
    _past(
        # Its balance is still due.
        "Crescent Event Management",
        "Nikah",
        "Riverside Hall",
        BIRIYANI | {"Brass kindi": 10},
        months_ago=2,
        day=13,
        then=(Paid(-3, {Way.CASH: 3000}), Billed(2, charges={Charge.TRANSPORT: 1500})),
    ),
    _past(
        HOME_OF,
        "Birthday party",
        "Family home",
        TEA,
        months_ago=2,
        day=20,
        then=(Billed(2, charges={Charge.TRANSPORT: 600}), Paid(2, {Way.UPI: REST})),
    ),
    _past(
        "Crescent Event Management",
        "Wedding",
        "Riverside Hall",
        WEDDING | {"Brass uruli, 36 inch": 1},
        months_ago=1,
        day=5,
        then=(
            Paid(-8, {Way.UPI: 15000}),
            Billed(2, charges={Charge.TRANSPORT: 2500, Charge.LOADING: 1200}),
            Paid(6, {Way.BANK_TRANSFER: REST}),
        ),
    ),
    _past(
        "Green Leaf Events",
        "Company lunch",
        "Lake View Hall",
        LUNCH,
        months_ago=1,
        day=12,
        then=(Billed(2, charges={Charge.TRANSPORT: 1500}), Paid(4, {Way.UPI: REST})),
    ),
    _past(
        "Pearl Events",
        "Nikah",
        "Community Hall",
        BIRIYANI | {"Chafing dish, round roll top, 6 litre": 6},
        months_ago=1,
        day=19,
        then=(Billed(2, charges={Charge.TRANSPORT: 1200}), Paid(3, {Way.CASH: REST})),
    ),
)


def bookings_of(today):
    """Every made-up booking, with its days counted from this day."""
    yield from BOOKINGS
    for months_ago, day, one in PAST:
        months = today.year * 12 + today.month - 1 - months_ago
        yield one.moved((date(months // 12, months % 12 + 1, day) - today).days)
