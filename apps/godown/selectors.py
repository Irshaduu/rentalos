"""Reading the godown's work: its Loading Sheets, the loads that left, what it does next, its
timetable, what came back, and what is missing or broken (docs/ARCHITECTURE.md).

The rules: docs/rules/godown.md.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from functools import cached_property
from itertools import groupby
from typing import NamedTuple
from uuid import UUID

from django.db.models import Exists, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, Lower
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.bookings.models import Booking, BookingLine, BorrowedItem, Status
from apps.bookings.selectors import (
    ShownStatus,
    WaitingLoad,
    borrowed_of,
    lines_of,
    shown_status,
    waiting_load,
    waiting_loads,
)
from apps.core.text import named_file
from apps.godown.models import (
    BorrowedPrice,
    GivenBack,
    GoneKind,
    GonePieces,
    GoneStep,
    Out,
    OutLine,
    ReturnCheck,
    ReturnLine,
    SheetPrint,
    Step,
)
from apps.stock.availability import standing_at, start_of
from apps.stock.holds import holds_of
from apps.stock.models import Item
from apps.stock.selectors import pieces_owned
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of

#: How many days the timetable shows, from today on (GODOWN-1).
DAYS_SHOWN = 8

# ---------------------------------------------------------------------------
# The loads that left


def outs_that_count(business, branch):
    """Every load that left, without those that were undone (GODOWN-9)."""
    return Out.objects.for_business(business).for_branch(branch).filter(undone_at=None)


def last_out(business, branch, booking):
    """The last load of a booking that left, or None. Only this one can be undone (GODOWN-9)."""
    outs = outs_that_count(business, branch).filter(booking=booking)
    return outs.select_related("made_by").order_by("-made_at", "-pk").first()


def find_out(business, branch, key):
    """A load that left, also one that was undone, or not found."""
    outs = Out.objects.for_business(business).for_branch(branch)
    return get_object_or_404(outs.select_related("made_by", "booking__customer"), pk=key)


def lines_of_out(business, branch, out):
    lines = OutLine.objects.for_business(business).for_branch(branch)
    return list(lines.filter(out=out).select_related("line__item", "borrowed").order_by("pk"))


def pieces_of_out(business, branch, out):
    """How many pieces really left with this load, borrowed ones too."""
    lines = OutLine.objects.for_business(business).for_branch(branch).filter(out=out)
    return lines.aggregate(loaded=Sum("loaded"))["loaded"] or 0


class MoreThanThere(NamedTuple):
    """An item of which more pieces are out, missing or broken than the system has."""

    item: Item
    pieces: int


def more_than_there(business, branch, items, now):
    """Those of these items of which more pieces are out, missing or broken than the system has,
    each with how many more. Their count in Stock is then wrong. It is asked after a save that is
    never refused because of it: a load that left (GODOWN-8), or a count of what came back
    (GODOWN-17)."""
    owned, holds = pieces_owned(business, branch, items), holds_of(business, branch, items, now)
    found = []
    for item in items:
        standing = standing_at(owned[item.pk], holds[item.pk], now)
        more = standing.out + standing.gone - standing.owned
        if more > 0:
            found.append(MoreThanThere(item, more))
    return found


# ---------------------------------------------------------------------------
# The two papers that go with a load


@dataclass(frozen=True)
class LoadingSheet:
    """The Loading Sheet of the load that waits, as it would print now (PAPER-11)."""

    booking: Booking
    load: WaitingLoad
    #: 1 for the first load. A second trip has a sheet of its own (GODOWN-11).
    trip: int
    #: The last print of this trip, or None.
    last: SheetPrint | None

    @property
    def groups(self):
        return _by_category(self.load.lines)

    @cached_property
    def mark(self):
        """Says what stands on the paper under its top: two sheets with one mark hold the same load.
        A rent, a note or the service staff are not on it, so a change of those asks for no new
        print. Nor do new Business details, which are only its top (GODOWN-5)."""
        booking = self.booking
        held = [
            booking.customer.name,
            booking.event,
            booking.venue.name,
            booking.venue.town,
            booking.contact_name,
            booking.contact_phone,
            booking.site_manager,
            str(booking.first_day),
            str(booking.last_day),
            *(at.timestamp() for at in (booking.loading_at, booking.setup_at, booking.back_at)),
            [[line.item.category.name, line.item.name, line.waiting] for line in self.load.lines],
            [[one.name, one.lender, one.waiting] for one in self.load.borrowed],
            # Only when there is something, as on the paper: so an older print stays right.
            *filter(None, [booking.for_godown]),
        ]
        return hashlib.sha256(json.dumps(held).encode()).hexdigest()

    @property
    def is_old(self):
        """Whether the paper in the godown is not right any more (GODOWN-5)."""
        return self.last is not None and self.last.mark != self.mark

    @property
    def next_copy(self):
        """The number of a print made now. One of a sheet that did not change is the same paper
        again, so it keeps the number."""
        if self.last is None:
            return 1
        return self.last.copy + 1 if self.is_old else self.last.copy

    def is_print_of_now(self, one):
        """Whether a print is still the right paper: it holds what the sheet holds now, and no other
        copy was printed after it."""
        return (one.trip, one.mark) == (self.trip, self.mark) and one.copy == self.last.copy


def loading_sheets(business, branch, bookings):
    """The Loading Sheet of each booking that has pieces to load, by its key. The queries stay the
    same however many bookings there are."""
    loads = waiting_loads(business, branch, bookings)
    waiting = [booking for booking in bookings if loads[booking.pk].parts]
    if not waiting:
        return {}
    outs = outs_that_count(business, branch).filter(booking__in=waiting)
    left = Counter(outs.values_list("booking", flat=True))
    prints = SheetPrint.objects.for_business(business).for_branch(branch)
    last = {
        (one.booking_id, one.trip): one
        for one in prints.filter(booking__in=waiting)
        .select_related("made_by")
        .order_by("made_at", "pk")
    }
    return {
        booking.pk: LoadingSheet(
            booking,
            loads[booking.pk],
            trip=left[booking.pk] + 1,
            last=last.get((booking.pk, left[booking.pk] + 1)),
        )
        for booking in waiting
    }


def loading_sheet(business, branch, booking):
    """The sheet of one booking, or None when nothing waits to be loaded."""
    return loading_sheets(business, branch, [booking]).get(booking.pk)


def old_sheets(business, branch, bookings):
    """The Loading Sheets that changed after their last print, by the key of the booking. It is
    asked only of a load that has not left yet: the paper that left is the right one (GODOWN-5)."""
    sheets = loading_sheets(business, branch, bookings)
    return {key: sheet for key, sheet in sheets.items() if sheet.is_old}


def find_print(business, branch, key):
    prints = SheetPrint.objects.for_business(business).for_branch(branch)
    return get_object_or_404(prints.select_related("booking__customer", "booking__venue"), pk=key)


@dataclass(frozen=True)
class DeliveryList:
    """What left the godown for a booking, on all its trips together, for the customer to sign
    (PAPER-12). No money. `pieces_out` of each line is what was sent."""

    booking: Booking
    lines: list
    borrowed: list
    #: When the last load left.
    left_at: datetime

    @property
    def groups(self):
        return _by_category(self.lines)

    @property
    def pieces(self):
        return sum(part.pieces_out for part in [*self.lines, *self.borrowed])


def delivery_list(business, branch, booking):
    """None before a load left."""
    out = last_out(business, branch, booking)
    if out is None:
        return None
    return DeliveryList(
        booking,
        lines=[line for line in lines_of(business, branch, [booking]) if line.pieces_out],
        borrowed=[one for one in borrowed_of(business, branch, booking) if one.pieces_out],
        left_at=out.made_at,
    )


def _by_category(lines):
    """Each category with its lines, which come in the order of the categories (GODOWN-4)."""
    return [(category, list(of_it)) for category, of_it in groupby(lines, _category_of)]


def _category_of(line):
    return line.item.category


# ---------------------------------------------------------------------------
# The next step


class Load(NamedTuple):
    """The pieces of one booking, borrowed ones too."""

    pieces: int
    pieces_out: int

    @property
    def waiting(self):
        return self.pieces - self.pieces_out


def loads_of(business, branch, bookings):
    """The load of each booking, by its key, with two queries however many bookings there are."""
    pieces, pieces_out = Counter(), Counter()
    keys = [booking.pk for booking in bookings]
    for rows in (
        BookingLine.objects.for_business(business).for_branch(branch),
        BorrowedItem.objects.for_business(business).for_branch(branch),
    ):
        sums = rows.filter(booking__in=keys).values_list("booking")
        for key, all_of_it, left in sums.annotate(all=Sum("pieces"), left=Sum("pieces_out")):
            pieces[key] += all_of_it
            pieces_out[key] += left
    return {key: Load(pieces[key], pieces_out[key]) for key in keys}


class Doing(StrEnum):
    """What the godown does with a booking."""

    MARK_OUT = "mark_out"
    RETURN_CHECK = "return_check"


@dataclass(frozen=True)
class NextStep:
    """What the godown does next with one booking. Every page asks here (next_steps())."""

    doing: Doing
    #: None for a second trip: it has no time of its own (GODOWN-11).
    due_at: datetime | None
    #: Whether its day has come. Home shows the step from then on (HOME-5).
    is_due: bool
    #: Since the day it was due (GODOWN-2). A second trip is never late.
    days_late: int
    #: Of the load that goes out, or that comes back.
    pieces: int
    is_second: bool = False


def next_steps(business, branch, bookings, now):
    """The next step of each booking, by its key, or None when the godown has nothing to do with it.
    The queries stay the same however many bookings there are."""
    loads = loads_of(business, branch, bookings)
    return {booking.pk: next_step(booking, loads[booking.pk], now) for booking in bookings}


def next_step(booking, load, now):
    days_late = booking.days_late(now)
    if booking.status == Status.BOOKED:
        return NextStep(
            Doing.MARK_OUT,
            due_at=booking.loading_at,
            is_due=_day_has_come(booking.loading_at, now),
            days_late=days_late,
            pieces=load.waiting,
        )
    if booking.status == Status.OUT and load.waiting:
        # Before the return check, which counts everything that left, together.
        return NextStep(
            Doing.MARK_OUT,
            due_at=None,
            is_due=True,
            days_late=0,
            pieces=load.waiting,
            is_second=True,
        )
    if booking.status == Status.OUT:
        return NextStep(
            Doing.RETURN_CHECK,
            due_at=booking.back_at,
            is_due=_day_has_come(booking.back_at, now),
            days_late=days_late,
            pieces=load.pieces_out,
        )
    return None


def _day_has_come(moment, now):
    return timezone.localdate(moment) <= timezone.localdate(now)


# ---------------------------------------------------------------------------
# The timetable


class Way(StrEnum):
    OUT = "out"
    BACK = "back"


@dataclass(frozen=True)
class Move:
    """One load of the timetable, going out or coming back."""

    booking: Booking
    way: Way
    #: None for a second trip, which goes out at any moment.
    at: datetime | None
    pieces: int
    days_late: int
    status: ShownStatus
    #: What goes out changed after its Loading Sheet was printed (GODOWN-5).
    sheet_is_old: bool = False


@dataclass(frozen=True)
class TimetableDay:
    date: date
    #: Second trips first, then by the clock.
    moves: list

    @property
    def going_out(self):
        return sum(move.way == Way.OUT for move in self.moves)

    @property
    def coming_back(self):
        return sum(move.way == Way.BACK for move in self.moves)


@dataclass(frozen=True)
class Timetable:
    #: The longest late first.
    late: list
    #: Today and tomorrow, and every other day that has a load.
    days: list

    @property
    def today(self):
        return self.days[0]


def timetable(business, branch, now):
    """What is late first, then the loads of today and the 7 days after it (GODOWN-1)."""
    today = timezone.localdate(now)
    dates = [today + timedelta(days=n) for n in range(DAYS_SHOWN)]
    bookings = list(
        Booking.objects.for_business(business)
        .for_branch(branch)
        # A load that is Out can have left long before its loading time.
        .filter(
            Q(status=Status.OUT)
            | Q(status=Status.BOOKED, loading_at__lt=start_of(dates[-1] + timedelta(days=1)))
        )
        .select_related("customer", "venue")
    )
    loads = loads_of(business, branch, bookings)
    old = old_sheets(business, branch, bookings)
    moves = [move for one in bookings for move in _moves_of(one, loads[one.pk], now, one.pk in old)]
    on_day = {day: [] for day in dates}
    for move in moves:
        day = timezone.localdate(move.at or now)
        if not move.days_late and day in on_day:
            on_day[day].append(move)
    return Timetable(
        late=sorted((move for move in moves if move.days_late), key=_by_the_clock),
        days=[
            TimetableDay(day, sorted(found, key=_by_the_clock))
            for place, (day, found) in enumerate(on_day.items())
            if found or place < 2
        ],
    )


def _by_the_clock(move):
    return (move.at is not None, move.at, move.booking.number)


def _moves_of(booking, load, now, sheet_is_old):
    """The load that goes out, when it has not left, and the one that comes back. Only the step that
    comes next can be late (GODOWN-2)."""
    step = next_step(booking, load, now)
    if step.doing == Doing.MARK_OUT:
        to_load = ShownStatus(_("To load"), "brand")
        move = _move(booking, Way.OUT, step.due_at, step.pieces, step.days_late, to_load, now)
        yield replace(move, sheet_is_old=sheet_is_old)
    is_out = booking.status == Status.OUT
    yield _move(
        booking,
        Way.BACK,
        booking.back_at,
        load.pieces_out if is_out else load.pieces,
        booking.days_late(now) if is_out else 0,
        ShownStatus(booking.get_status_display()),
        now,
    )


def _move(booking, way, at, pieces, days_late, status, now):
    if days_late:
        status = shown_status(booking, now, with_money=False)
    return Move(booking, way, at, pieces, days_late, status)


# ---------------------------------------------------------------------------
# The return check


class Counted(NamedTuple):
    """The count of one line: how many went out, how many came back, and how many of those are
    broken (GODOWN-12)."""

    sent: int
    back: int
    broken: int

    @property
    def missing(self):
        return self.sent - self.back


@dataclass(frozen=True)
class LoadToCount:
    """Everything of a booking that was marked Out, together (GODOWN-11), in the order of its
    Loading Sheet (GODOWN-4)."""

    lines: list
    borrowed: list
    #: The count that counts now. None before the first one.
    last: ReturnCheck | None
    #: The key of its first Out. A second trip leaves it as it is. When the first one is undone and
    #: marked again, this is another load, and nothing counted for the one before is about it.
    first_out: UUID | None

    @property
    def parts(self):
        return [*self.lines, *self.borrowed]

    @property
    def after(self):
        """Says which count was the last one when a page was opened. A save that comes with another
        one knows that somebody else counted meanwhile."""
        return str(self.last.pk) if self.last else ""


def load_to_count(business, branch, booking):
    return LoadToCount(
        lines=[line for line in lines_of(business, branch, [booking]) if line.pieces_out],
        borrowed=[one for one in borrowed_of(business, branch, booking) if one.pieces_out],
        last=last_check(business, branch, booking),
        first_out=outs_that_count(business, branch)
        .filter(booking=booking)
        .order_by("made_at", "pk")
        .values_list("pk", flat=True)
        .first(),
    )


def last_check(business, branch, booking):
    """The count that counts, or None. One that was done again counts no more (GODOWN-17).
    `is_again` says whether another one was there before it."""
    checks = ReturnCheck.objects.for_business(business).for_branch(branch).filter(booking=booking)
    replaced = Exists(checks.filter(replaced_at__isnull=False))
    return (
        checks.filter(replaced_at=None)
        .annotate(is_again=replaced)
        .select_related("made_by")
        .first()
    )


def saved_check(business, branch, booking, key):
    """The count of this booking that a page already saved, or None (docs/ARCHITECTURE.md, Saving
    once)."""
    checks = ReturnCheck.objects.for_business(business).for_branch(branch)
    return checks.filter(booking=booking, pk=key).first()


def counts_of(business, branch, check):
    """What was counted on each line, by the key of its line or its borrowed item."""
    lines = ReturnLine.objects.for_business(business).for_branch(branch).filter(count=check)
    return {
        line.line_id or line.borrowed_id: Counted(line.sent, line.back, line.broken)
        for line in lines
    }


def why_no_count(business, branch, booking):
    """Why a booking cannot be counted now, in words, or nothing when it can: when it is Out, and
    then again until the final bill (GODOWN-17)."""
    if booking.status == Status.OUT:
        if waiting_load(business, branch, booking).parts:
            return _(
                "Some pieces still wait for a second trip. Mark them Out, or take them off, then "
                "count."
            )
        return ""
    if booking.status != Status.BACK:
        said = _("It is %(status)s now, so it cannot be counted.")
        return said % {"status": booking.get_status_display()}
    if _steps_that_count(business, branch).filter(gone__count__booking=booking).exists():
        return _(
            "Some missing pieces are marked as come back, so it cannot be counted again. Undo that "
            "first."
        )
    return ""


# ---------------------------------------------------------------------------
# Missing and broken


@dataclass(frozen=True)
class GoneNow:
    """One row of gone pieces, and how many of them are still missing, or broken, now. A missing one
    that came back broken is broken (GODOWN-19). Once the final bill charged them nothing of the row
    is open: then these are the pieces that stay charged (GODOWN-20, GODOWN-21)."""

    row: GonePieces
    missing: int
    broken: int
    is_charged: bool


def _steps_that_count(business, branch):
    """What happened to gone pieces after the count, without what was undone (GODOWN-24)."""
    return GoneStep.objects.for_business(business).for_branch(branch).filter(undone_at=None)


def gone_now(business, branch, *, with_prices=False, **which):
    """The gone pieces of every count that counts, as they stand now, with one query. This is the
    one place that takes the steps off, so the holds, the lists and the bills all say the same.
    `which` narrows it, like `count__booking` or `is_charged`.

    `with_prices` puts the price of one on each row, as `price_now`: the one of that day, or the one
    set later (GODOWN-16); of a borrowed piece, the one a person typed last (GODOWN-23). Only for a
    role that sees money.
    """
    steps = _steps_that_count(business, branch).filter(gone=OuterRef("pk"))

    def pieces_that(step):
        of_it = steps.filter(step=step).order_by().values("gone").annotate(n=Sum("pieces"))
        return Coalesce(Subquery(of_it.values("n")), 0)

    rows = (
        GonePieces.objects.for_business(business)
        .for_branch(branch)
        .filter(count__replaced_at=None)
        .select_related("line__item__category", "borrowed", "count__booking__customer")
        .defer("price", "line__item__purchase_price")
        .annotate(
            photo_key=F("line__item__photo__pk"),
            whole=pieces_that(Step.CAME_BACK_WHOLE),
            came_broken=pieces_that(Step.CAME_BACK_BROKEN),
            found=pieces_that(Step.FOUND),
            is_charged=Exists(steps.filter(step=Step.CHARGED)),
        )
        .filter(**which)
        # Borrowed ones last, and what is missing of a line before what is broken.
        .order_by(
            "count__made_at",
            "count__booking__number",
            "line__item__category__place",
            Lower("line__item__name"),
            "line__item_id",
            "borrowed_id",
            "-kind",
        )
    )
    if with_prices:
        typed = BorrowedPrice.objects.for_business(business).for_branch(branch)
        newest = typed.filter(borrowed=OuterRef("borrowed")).order_by("-made_at", "-pk")
        rows = rows.annotate(
            price_now=Coalesce(
                "price", "line__item__purchase_price", Subquery(newest.values("price")[:1])
            )
        )
    return [_as_it_stands(row) for row in rows]


def _as_it_stands(row):
    if row.line:
        # Where components/tile.html looks for it.
        row.line.item.photo_key = row.photo_key
    if row.kind == GoneKind.BROKEN:
        return GoneNow(row, missing=0, broken=row.pieces, is_charged=row.is_charged)
    return GoneNow(
        row,
        missing=row.pieces - row.whole - row.came_broken - row.found,
        broken=row.came_broken,
        is_charged=row.is_charged,
    )


@dataclass(frozen=True)
class GoneOfALine:
    """The pieces of one line that are missing now, or that are broken: still open, or charged."""

    #: The row they come from. On the row of missing pieces a person marks what came back.
    row: GonePieces
    kind: GoneKind
    pieces: int
    #: Of one piece. None when it is not known yet, or for a role that sees no money.
    price: Decimal | None

    @property
    def booking(self):
        return self.row.count.booking

    @property
    def name(self):
        return self.row.name

    @property
    def full_name(self):
        """With the word that tells a borrowed one from an item of ours."""
        return _("%(name)s, borrowed") % {"name": self.name} if self.row.borrowed else self.name

    @property
    def amount(self):
        return None if self.price is None else self.pieces * self.price


@dataclass(frozen=True)
class Gone:
    """The Missing & Damage list of a booking: what is still open of it (GODOWN-20), or what its
    final bill charged."""

    rows: list
    #: What was charged, less what was found since. What it cost stands on the final bill, because a
    #: price can change after it (BILL-11).
    charged: list = field(default_factory=list)

    @property
    def missing(self):
        return self._pieces(GoneKind.MISSING)

    @property
    def broken(self):
        return self._pieces(GoneKind.BROKEN)

    def _pieces(self, kind):
        return sum(one.pieces for one in self.rows if one.kind == kind)

    @property
    def amount(self):
        """Of those whose price is known."""
        return sum((one.amount for one in self.rows if one.amount is not None), Decimal("0"))

    @property
    def names_with_no_price(self):
        """No bill can be made before each of these has its price (GODOWN-22, BILL-9). For a role
        that sees money: for another one no price was read. A borrowed one says so, because it often
        has the name of an item of ours that has its price."""
        return list(dict.fromkeys(one.full_name for one in self.rows if one.price is None))

    @property
    def taken(self):
        """How many pieces of each item leave the stock when these are charged. A borrowed one was
        never stock (BORROW-2)."""
        return pieces_of_stock(self.rows)


def pieces_of_stock(rows):
    """How many pieces of each item stand on these rows, without the borrowed ones."""
    pieces = Counter()
    for one in rows:
        if one.row.line:
            pieces[one.row.line.item] += one.pieces
    return dict(pieces)


def gone_of(business, branch, booking, *, with_prices=False):
    """The missing and broken pieces of a booking that are still open, in the order of its Loading
    Sheet, and those that were charged. The booking's page and both bills read them here."""
    rows = gone_now(business, branch, with_prices=with_prices, count__booking=booking)
    return Gone(
        rows=_each_kind([one for one in rows if not one.is_charged]),
        charged=[
            replace(one, price=None) for one in _each_kind([one for one in rows if one.is_charged])
        ],
    )


def all_gone(business, branch, **which):
    """What is still open of every booking, or as `which` narrows it, the first one counted first.
    PostgreSQL leaves out what was charged: that grows with every season, and every look at what is
    available asks here."""
    return _each_kind(gone_now(business, branch, is_charged=False, **which))


def _each_kind(rows):
    """Each kind of a line once: the broken ones of the count, and those that came back broken
    later, together. Both have the price of one day."""
    found = []
    for _key, of_it in groupby(rows, key=lambda gone: (gone.row.count_id, gone.row.part)):
        of_it = list(of_it)
        for kind, pieces in (
            (GoneKind.MISSING, sum(gone.missing for gone in of_it)),
            (GoneKind.BROKEN, sum(gone.broken for gone in of_it)),
        ):
            if pieces:
                row = of_it[0].row
                found.append(GoneOfALine(row, kind, pieces, getattr(row, "price_now", None)))
    return found


def find_gone(business, branch, key):
    """A row of gone pieces, also of a count that was done again since, or not found."""
    rows = GonePieces.objects.for_business(business).for_branch(branch)
    return get_object_or_404(
        rows.select_related("line__item", "borrowed", "count__booking__customer"), pk=key
    )


def still_missing(business, branch, row):
    """How many pieces of this row nobody has found yet, and nobody was charged for. None when it
    was counted again since."""
    return _missing_of(business, branch, row, is_charged=False)


def still_charged(business, branch, row):
    """How many missing pieces of this row the final bill charged, less those found since. A broken
    one is here already, so nobody finds it (GODOWN-21)."""
    return _missing_of(business, branch, row, is_charged=True)


def _missing_of(business, branch, row, *, is_charged):
    found = gone_now(business, branch, pk=row.pk)
    if not found:
        return None
    return found[0].missing if found[0].is_charged == is_charged else 0


@dataclass(frozen=True)
class CameBack:
    """What one save marked as come back, of one row: some whole, some broken (GODOWN-19). Or, after
    the final bill, as found (GODOWN-21)."""

    steps: list

    @property
    def first(self):
        """Its key is in the address of the undo."""
        return self.steps[0]

    @property
    def name(self):
        return self.first.gone.name

    @property
    def pieces(self):
        """How many of each: {"whole": 2, "broken": 0}."""
        of_step = {one.step: one.pieces for one in self.steps}
        return {
            "whole": of_step.get(Step.CAME_BACK_WHOLE, 0),
            "broken": of_step.get(Step.CAME_BACK_BROKEN, 0),
        }

    @property
    def found(self):
        """How many were found after the final bill charged them. 0 for a save before it."""
        return self.first.pieces if self.first.step == Step.FOUND else 0


def came_back_of(business, branch, booking):
    """Every save that marked missing pieces of this booking as come back, or as found, the first
    one first."""
    steps = _marked_by_a_person(_steps_that_count(business, branch))
    steps = steps.filter(gone__count__booking=booking).order_by("made_at", "send_key", "-step")
    return [CameBack(list(of_it)) for _key, of_it in groupby(steps, key=lambda one: one.send_key)]


def steps_sent_with(business, branch, send_key):
    """The steps that one form saved, also when they were undone. Empty when it saved none."""
    steps = _marked_by_a_person(GoneStep.objects.for_business(business).for_branch(branch))
    return list(steps.filter(send_key=send_key).order_by("-step"))


def find_step(business, branch, key):
    """One step of gone pieces, also one that was undone, or not found."""
    steps = GoneStep.objects.for_business(business).for_branch(branch)
    return get_object_or_404(_marked_by_a_person(steps), pk=key)


def charges_of(business, branch, booking):
    """What the final bill of this booking charged, one step for each row (GODOWN-20)."""
    steps = _steps_that_count(business, branch)
    return steps.filter(gone__count__booking=booking, step=Step.CHARGED)


def found_of(business, branch, booking):
    """What was found of it since, one step for each save (GODOWN-21)."""
    steps = _steps_that_count(business, branch)
    return steps.filter(gone__count__booking=booking, step=Step.FOUND)


def _marked_by_a_person(steps):
    """These steps with what each is about, but for the charges: a final bill makes them, and only
    its cancel takes them back."""
    return (
        steps.exclude(step=Step.CHARGED)
        .select_related(
            "made_by", "gone__line__item", "gone__borrowed", "gone__count__booking__customer"
        )
        .defer("gone__price", "gone__line__item__purchase_price")
    )


# ---------------------------------------------------------------------------
# Borrowed items that go back to their owner


@dataclass(frozen=True)
class ToGiveBack:
    """A borrowed item that came back whole, and how many of its pieces are not given back to their
    owner yet. Missing and broken ones are not waited for (BORROW-4)."""

    borrowed: BorrowedItem
    booking: Booking
    came_back: int
    given_back: int

    @property
    def pieces(self):
        return self.came_back - self.given_back


def _given_back(business, branch):
    """Every time that pieces were given back, without what was undone."""
    return GivenBack.objects.for_business(business).for_branch(branch).filter(undone_at=None)


def to_give_back(business, branch, **which):
    """Every borrowed item that was counted, the first one counted first, also those that are all
    given back. `which` narrows it, like `count__booking`."""
    given = _given_back(business, branch).filter(borrowed=OuterRef("borrowed"))
    later = _steps_that_count(business, branch).filter(
        gone__borrowed=OuterRef("borrowed"),
        gone__count=OuterRef("count"),
        step__in=(Step.CAME_BACK_WHOLE, Step.FOUND),
    )

    def pieces_of(rows, by):
        of_it = rows.order_by().values(by).annotate(n=Sum("pieces"))
        return Coalesce(Subquery(of_it.values("n")), 0)

    lines = (
        ReturnLine.objects.for_business(business)
        .for_branch(branch)
        .filter(count__replaced_at=None, borrowed__isnull=False, **which)
        .select_related("borrowed", "count__booking__customer")
        .annotate(given=pieces_of(given, "borrowed"), later=pieces_of(later, "gone__borrowed"))
        .order_by("count__made_at", "count__booking__number", "borrowed_id")
    )
    return [
        ToGiveBack(
            line.borrowed, line.count.booking, line.back - line.broken + line.later, line.given
        )
        for line in lines
    ]


def left_to_give_back(business, branch, borrowed):
    """How many pieces of this borrowed item its owner still waits for. None before the return
    check: then nobody knows how many came back."""
    return sum(one.pieces for one in to_give_back(business, branch, borrowed=borrowed))


def times_given_back(business, branch, booking):
    """Each time that borrowed pieces of this booking were given back, the first one first."""
    times = _given_back(business, branch).filter(borrowed__booking=booking)
    return list(times.select_related("made_by", "borrowed").order_by("made_at", "pk"))


def saved_given_back(business, branch, borrowed, key):
    """What a form already saved, or None (docs/ARCHITECTURE.md, Saving once)."""
    times = GivenBack.objects.for_business(business).for_branch(branch)
    return times.filter(borrowed=borrowed, pk=key).first()


def find_given_back(business, branch, key):
    """One time that pieces were given back, also one that was undone, or not found."""
    times = GivenBack.objects.for_business(business).for_branch(branch)
    return get_object_or_404(times.select_related("made_by", "borrowed__booking__customer"), pk=key)


def find_borrowed(business, branch, key):
    """A borrowed item of a booking, or not found."""
    borrowed = BorrowedItem.objects.for_business(business).for_branch(branch)
    return get_object_or_404(borrowed.select_related("booking__customer"), pk=key)


def price_of_borrowed(business, branch, borrowed):
    """What one piece of a borrowed item costs, as it was typed last, or None (GODOWN-23)."""
    typed = BorrowedPrice.objects.for_business(business).for_branch(branch)
    newest = typed.filter(borrowed=borrowed).order_by("-made_at", "-pk").first()
    return newest.price if newest else None


# ---------------------------------------------------------------------------
# The Missing & Damage bill


@dataclass(frozen=True)
class DamageBill:
    """Everything the Missing & Damage bill prints (PAPER-13), for its page and its file alike
    (PAPER-1). It goes to the customer, so it never says that something was borrowed."""

    booking: Booking
    #: The day it is made: its pieces are those that are open now.
    day: date
    details: BusinessDetails
    gone: Gone

    @property
    def why_not(self):
        """Why it cannot be sent yet, in words, or nothing when it can."""
        return why_no_damage_bill(self.gone)

    @property
    def file_name(self):
        # In plain letters whatever the language of the page (PAPER-7), so not translated.
        what = f"Missing and Damage {self.booking.number}"
        return named_file([self.booking.customer.name], what)


def damage_bill(business, branch, booking, *, now):
    """The paper of what is missing or broken of a booking, with its prices: so only for a role that
    may send it. None when there is nothing to send: only a booking that is Back has one, because
    its final bill then charges the same pieces (GODOWN-20)."""
    if booking.status != Status.BACK:
        return None
    gone = gone_of(business, branch, booking, with_prices=True)
    if not gone.rows:
        return None
    day = timezone.localdate(now)
    return DamageBill(booking=booking, day=day, details=details_of(business), gone=gone)


def why_no_damage_bill(gone):
    """Which items the Missing & Damage bill waits for, in words, or nothing when each has its price
    (GODOWN-22). For a role that sees money."""
    names = gone.names_with_no_price
    if not names:
        return ""
    said = _(
        "No price yet: %(names)s. The bill can be sent once the Owner or the Accountant has typed "
        "what one costs."
    )
    return said % {"names": ", ".join(names)}
