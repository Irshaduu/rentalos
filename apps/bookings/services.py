"""Changes to the estimates and bookings, and to the venues: rules that change data
(docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md and docs/rules/availability.md. A service that looks at the clock
or writes a time takes `now`; with none it reads the clock after its lock, so a save that waited
never decides with an old time. Locks are taken in one order for the whole system
(CONTRIBUTING.md).
"""

from collections import defaultdict
from datetime import timedelta
from typing import Any, NamedTuple

from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bookings.models import (
    ABOUT_MONEY,
    Booking,
    BookingChange,
    BookingCounter,
    BookingLine,
    BorrowedItem,
    FollowUp,
    Status,
    StatusChange,
    Venue,
    What,
)
from apps.bookings.selectors import (
    look_at_bookings,
    mark_of_what_left,
    same_venue,
    saved_booking,
    venues_for,
    waiting_load,
)
from apps.bookings.times import whole_minute, with_moved_times
from apps.businesses.services import save_once
from apps.core.money import in_rupees
from apps.core.text import tidy
from apps.customers.services import lock_customers, mark_typed_twice
from apps.stock.selectors import DAYS_AHEAD
from apps.stock.services import lock_items

#: What a person types about a booking, in the order of its form, and so what change_booking() may
#: change. Its changes are kept in this order too.
TYPED = (
    What.CUSTOMER,
    What.EVENT,
    What.FIRST_DAY,
    What.LAST_DAY,
    What.VENUE,
    What.LOADING,
    What.SETUP,
    What.BACK,
    What.SITE_MANAGER,
    What.SERVICE_STAFF,
    What.CONTACT_NAME,
    What.CONTACT_PHONE,
    What.NOTE,
)
WORDS = {What.EVENT, What.SITE_MANAGER, What.CONTACT_NAME, What.NOTE}
TIMES = {What.LOADING, What.SETUP, What.BACK}

#: What a person types about a borrowed item.
TYPED_BORROWED = {What.NAME, What.LENDER, What.PIECES, What.RENT, What.COST}

#: What of the event's details can still change, by where the booking is (BOOK-15).
ONCE_BACK = {
    What.EVENT,
    What.SITE_MANAGER,
    What.SERVICE_STAFF,
    What.CONTACT_NAME,
    What.CONTACT_PHONE,
    What.NOTE,
}
MAY_CHANGE = {
    Status.ESTIMATE: set(TYPED),
    Status.BOOKED: set(TYPED),
    Status.OUT: {*ONCE_BACK, What.BACK},
    Status.BACK: ONCE_BACK,
    Status.BILLED: set(),
    Status.CANCELLED: set(),
}
#: Where its pieces can. Once it is Out only those that wait: they are added for a second trip, and
#: can be lowered until they leave (GODOWN-11).
TAKES_PIECES = (Status.ESTIMATE, Status.BOOKED, Status.OUT)

#: The most rows one booking holds (BOOK-25). Django refuses a form of more than 1,000 boxes, and
#: everything typed on it would be lost.
MOST_ITEMS = 300
MOST_BORROWED = 30
TOO_MANY_ITEMS = gettext_lazy("One estimate holds at most 300 items.")
TOO_MANY_BORROWED = gettext_lazy("One estimate holds at most 30 borrowed items.")

DAY_PASSED = gettext_lazy("This day has passed.")
TOO_FAR_AHEAD = gettext_lazy("This is more than two years ahead.")

#: When the first call about an estimate is, and how near an event brings it forward (FOLLOW-1).
FIRST_CALL = timedelta(days=2)
A_NEAR_EVENT = timedelta(days=7)
TOMORROW = timedelta(days=1)


# ---------------------------------------------------------------------------
# The one place that decides whether a booking may take its pieces


class PiecesShort(ValidationError):
    """A booking cannot have all its pieces over its trip (AVAIL-13), and nothing was saved.

    `short` is the lines that are short, each with how its item stands and what holds it, so the
    page can lead to those bookings.
    """

    def __init__(self, short):
        super().__init__([_words_of(one) for one in short])
        self.short = short


def _words_of(one):
    said = {"item": one.line.item.name, "pieces": floatformat(one.look.short, "0g")}
    holders = [
        _("%(customer)s (booking %(number)s: %(has)s)")
        % {"customer": holder.customer, "number": holder.number, "has": holder.has}
        for holder in one.holders
    ]
    said["owned"] = floatformat(one.look.standing.owned, "0g")
    if not holders:
        return _("%(item)s: %(pieces)s short. You own %(owned)s.") % said
    said["holders"] = ", ".join(holders)
    return _("%(item)s: %(pieces)s short. You own %(owned)s. Held by %(holders)s.") % said


def _refuse_if_short(booking, now, *, only=None):
    """Refuses to let a booking take its pieces when they are not free over its whole trip, from
    now on (AVAIL-12, AVAIL-13). There is no way around it.

    Every service that books, or asks for more on a booking, saves first and then comes here,
    inside its transaction and with its items locked. So it looks at what was really saved, with
    the count that every page shows, and a refusal takes the save back. `only` is the keys of the
    items to look at, when the others did not ask for more (AVAIL-14).
    """
    _refuse_a_time_back_that_passed(booking, now)
    look = look_at_bookings(booking.business, booking.branch, [booking], now)[booking.pk]
    short = [one for one in look.short if only is None or one.line.item_id in only]
    if short:
        raise PiecesShort(short)


def _refuse_a_time_back_that_passed(booking, now):
    """Such a booking would hold its pieces until midnight, or with no end (AVAIL-4)."""
    if booking.back_at <= now:
        raise ValidationError({"back_at": _("This time has passed. Type the new time back.")})


# ---------------------------------------------------------------------------
# Making an estimate, or a booking at once


@transaction.atomic
def make_estimate(
    business, branch, key, by, *, customer, pieces, borrowed=None, booked=False, now=None, **typed
):
    """Makes an estimate with its number, its lines and its first follow-up, under the key its form
    was opened with (BOOK-1, BOOK-3). With `booked`, the customer said yes on the first call, and
    it is a booking at once (BOOK-13).

    `pieces` is how many of each item, by the item's key; each rent is copied from the stock
    (BOOK-7). `borrowed` is the boxes of each borrowed item, by a key that the form made. `typed`
    is the event's details.

    Answers with the booking and whether this call saved it: the same form sent twice makes one,
    and uses one number (BOOK-14).
    """
    customer = lock_customers(business, [customer.pk])[customer.pk]
    counter = _lock_counter(business, branch)
    # Asked after the lock: a second tap waits there, and then finds the first one.
    if saved := saved_booking(business, branch, key):
        return saved, False
    pieces = {item: count for item, count in pieces.items() if count}
    borrowed = {one: boxes for one, boxes in (borrowed or {}).items() if boxes["pieces"]}
    _refuse_too_many(len(pieces), len(borrowed))
    items = lock_items(business, pieces)
    now = now or timezone.now()
    counter.last_number += 1
    counter.save(update_fields=["last_number"])

    booking = Booking(
        id=key,
        business=business,
        branch=branch,
        number=counter.last_number,
        status=Status.BOOKED if booked else Status.ESTIMATE,
        customer=customer,
        **_cleaned(typed),
    )
    _check(booking, now, is_new=True, day_is_new=True, has_pieces=bool(pieces or borrowed))
    booking, _saved_now = save_once(booking)

    lines = [
        BookingLine(
            business=business,
            branch=branch,
            booking=booking,
            item=items[item],
            pieces=count,
            rent=items[item].rent,
        )
        for item, count in pieces.items()
    ]
    BookingLine.objects.for_business(business).for_branch(branch).bulk_create(lines)
    for one, boxes in borrowed.items():
        _add_borrowed(booking, one, boxes)

    _keep_status(booking, by, now)
    if booked:
        _refuse_if_short(booking, now)
    else:
        _open_first_call(booking, now)
    return booking, True


def _lock_counter(business, branch):
    """The branch's counter of numbers, locked until the transaction ends. So two estimates never
    take one number, and a save that fails uses none (BOOK-1)."""
    counters = BookingCounter.objects.for_business(business).for_branch(branch)
    counter, _made = counters.select_for_update(no_key=True).get_or_create(
        business=business, branch=branch
    )
    return counter


def _cleaned(typed):
    """What a person typed about a booking, ready to save. Times are whole minutes."""
    if unknown := typed.keys() - TYPED:
        raise ValueError(f"A booking's {', '.join(sorted(unknown))} cannot be typed here.")
    ways = dict.fromkeys(WORDS, tidy) | dict.fromkeys(TIMES, whole_minute)
    return {box: ways[box](value) if box in ways else value for box, value in typed.items()}


def _add_borrowed(booking, key, boxes):
    """Adds a borrowed item under the key its form made (BORROW-1). Answers with it, and whether
    this call saved it."""
    return save_once(
        BorrowedItem(
            id=key,
            business=booking.business,
            branch=booking.branch,
            booking=booking,
            **_cleaned_borrowed(boxes),
        ),
        parent="booking",
    )


def _cleaned_borrowed(boxes):
    if unknown := boxes.keys() - TYPED_BORROWED:
        raise ValueError(f"A borrowed item's {', '.join(sorted(unknown))} cannot be typed here.")
    words = {What.NAME, What.LENDER}
    return {box: tidy(value) if box in words else value for box, value in boxes.items()}


def _refuse_too_many(items, borrowed):
    """The form of an estimate must never be too long to send (BOOK-25). The button that adds one
    says it too, but two people can each add the last one."""
    problems = [TOO_MANY_ITEMS] if items > MOST_ITEMS else []
    if borrowed > MOST_BORROWED:
        problems.append(TOO_MANY_BORROWED)
    if problems:
        raise ValidationError(problems)


def why_not_on(day, now):
    """Why an estimate cannot be made for this day, or moved to it (BOOK-3). Empty when it can."""
    today = timezone.localdate(now)
    if day < today:
        return DAY_PASSED
    return TOO_FAR_AHEAD if day > _last_day(now) else ""


def _last_day(now):
    return timezone.localdate(now) + timedelta(days=DAYS_AHEAD)


def _check(booking, now, *, is_new, has_pieces, day_is_new=False):
    """Everything a booking must be before it is saved, but for its pieces. Every reason to refuse
    comes at once, each beside its box. `day_is_new` says that its first day is typed with this
    save: a saved one stays on its day once that has passed, and is never moved to such a day."""
    problems = defaultdict(list)
    last = _last_day(now)
    if is_new and booking.loading_at < whole_minute(now):
        problems["loading_at"].append(_("This time has passed."))
    if day_is_new and (why := why_not_on(booking.first_day, now)):
        problems["first_day"].append(why)
    elif booking.last_day > last:
        problems["last_day"].append(TOO_FAR_AHEAD)
    elif timezone.localdate(booking.back_at) > last:
        problems["back_at"].append(TOO_FAR_AHEAD)
    if booking.venue_id and not _may_be_at(booking):
        problems["venue"].append(_("This is the home of another customer."))
    if not has_pieces:
        problems[NON_FIELD_ERRORS].append(_("Add at least one item."))
    try:
        # The key is left to PostgreSQL (save_once).
        booking.full_clean(exclude={"id", *problems})
    except ValidationError as refused:
        refused.update_error_dict(problems)
    if problems:
        raise ValidationError(dict(problems))


def _may_be_at(booking):
    """Whether this customer may be there: at any hall, and at their own home (VENUE-2). It is read
    again, because a home can move to the right customer while a form is open (CUST-8)."""
    venues = venues_for(booking.business, booking.customer)
    return venues.filter(pk=booking.venue_id).exists()


def _keep_status(booking, by, now, *, why="", note=""):
    """The one place that writes what a booking became, who did it and when (BOOK-2)."""
    change = StatusChange(
        business=booking.business,
        branch=booking.branch,
        booking=booking,
        status=booking.status,
        why=why,
        note=tidy(note),
        made_by=by,
        made_at=now,
    )
    change.full_clean()
    change.save()


# ---------------------------------------------------------------------------
# From an estimate to a booking, or to nothing


def lock_booking(business, branch, key):
    """This branch's booking, locked until the transaction ends."""
    bookings = Booking.objects.for_business(business).for_branch(branch)
    booking = get_object_or_404(bookings.select_for_update(no_key=True), pk=key)
    # The same records, known already, so nobody reads them again.
    booking.business, booking.branch = business, branch
    return booking


def _lines_of(booking):
    """Its lines by the key of the item, those taken off too."""
    return {line.item_id: line for line in _rows_of_lines(booking)}


@transaction.atomic
def make_it_a_booking(business, branch, key, by, *, now=None):
    """Turns an estimate into a booking, which holds its pieces from now on (BOOK-12). Answers with
    it, and whether this call did it: a second tap finds a booking, and changes nothing."""
    booking = lock_booking(business, branch, key)
    if booking.status == Status.CANCELLED:
        raise ValidationError(_("It is cancelled. Make a copy of it."))
    if booking.status != Status.ESTIMATE:
        return booking, False
    lock_items(business, _lines_of(booking))
    now = now or timezone.now()
    if booking.date_has_passed(now):
        raise ValidationError({"first_day": DAY_PASSED})
    booking.status = Status.BOOKED
    # From now on it needs its venue.
    _check(booking, now, is_new=False, has_pieces=True)
    booking.save(update_fields=["status"])
    _keep_status(booking, by, now)
    _close_call(booking, by, now)
    _refuse_if_short(booking, now)
    return booking, True


@transaction.atomic
def cancel_booking(business, branch, key, by, *, why, note="", now=None):
    """Cancels an estimate, or a booking that has not gone Out, with a reason from the list
    (BOOK-20). It is kept, and its pieces are free at once. Answers with it, and whether this call
    did it."""
    booking = lock_booking(business, branch, key)
    if booking.status == Status.CANCELLED:
        return booking, False
    if not booking.can_be_cancelled:
        raise ValidationError(_("It has gone Out, so it cannot be cancelled."))
    # A booking that waits for these pieces then sees them free.
    lock_items(business, _lines_of(booking))
    now = now or timezone.now()
    booking.status = Status.CANCELLED
    booking.save(update_fields=["status"])
    _keep_status(booking, by, now, why=why, note=note)
    _close_call(booking, by, now)
    return booking, True


@transaction.atomic
def keep_sent_day(business, branch, key, *, now=None):
    """Keeps the day the estimate went to the customer. Only the first one counts (BOOK-11)."""
    booking = lock_booking(business, branch, key)
    if booking.sent_on is None:
        booking.sent_on = timezone.localdate(now)
        booking.save(update_fields=["sent_on"])
    return booking


# ---------------------------------------------------------------------------
# Changing one


class Edit(NamedTuple):
    """One thing as this person's page opened with it, and as they left it. So a save knows when
    somebody else changed the same thing meanwhile (BOOK-16)."""

    was: Any
    now: Any


class ChangedMeanwhile(ValidationError):
    """Somebody else changed the same line, or the same box of a borrowed item, after this
    person's page opened (BOOK-16). Nothing was saved. `there` is the lines and borrowed items as
    they are now."""

    def __init__(self, taken):
        """`taken` is each line or borrowed item, with the boxes that both changed."""
        super().__init__([_changed_meanwhile(one, boxes) for one, boxes in taken])
        self.there = [one for one, _boxes in taken]


class LeftMeanwhile(ValidationError):
    """A load of the booking left, or was undone, after this person's page opened, and they changed
    pieces. Nothing was saved: they typed their counts for another load (BOOK-16)."""

    def __init__(self):
        super().__init__(
            _("What has left the godown changed meanwhile. Look at the pieces, then save again.")
        )


def _changed_meanwhile(one, boxes):
    is_line = isinstance(one, BookingLine)
    said = _("%(item)s: somebody else changed it meanwhile.")
    words = [said % {"item": one.item.name if is_line else one.name}]
    words += [_holds_now(box, getattr(one, box)) for box in boxes]
    if is_line or one.pieces:
        # Of a borrowed item that was taken off, only its count brings it back.
        words.append(_("What you typed still stands here, and your next save keeps it."))
    return " ".join(words)


def _holds_now(box, value):
    if box == What.PIECES:
        return _("It is %(pieces)s now.") % {"pieces": floatformat(value, "0g")}
    label = What(box).label
    if value is None:
        return _("%(box)s: empty now.") % {"box": label}
    if box in ABOUT_MONEY:
        value = in_rupees(value)
    return _("%(box)s: %(value)s now.") % {"box": label, "value": value}


@transaction.atomic
def change_booking(
    business, branch, key, by, *, changes=None, pieces=None, borrowed=None, left_mark=None, now=None
):
    """Changes an estimate or a booking, as far as it still can (BOOK-15), and keeps every change
    (BOOK-17). Answers with it, and whether anything changed.

    It is given only what this person changed (BOOK-16): `changes` is the event's details;
    `pieces` an Edit of the count for each item, by its key, where an item not there yet was 0 and
    one taken off is now 0 (BOOK-18); `borrowed` an Edit of the boxes of each borrowed item, by
    its key, where a new one was {}. `left_mark` is what their page said has left the godown
    (mark_of_what_left()): when that is another load by now, no pieces are changed.

    When the first or the last day changed, `changes` also holds the last day and the three times
    as the page showed them, those that nobody touched too. What is not given moves with the event
    (BOOK-4), so something else would be saved than the person saw.

    A booking that asks for more is checked again: more pieces of an item, an earlier loading or a
    later time back. Anything else is saved also while it is short (AVAIL-14). A new time back is
    always still to come. Once it is Out, a later one is a fact, and is never refused because of
    another booking (AVAIL-15).
    """
    changes, pieces, borrowed = dict(changes or {}), pieces or {}, borrowed or {}
    if "customer" in changes:
        customer = changes["customer"].pk
        changes["customer"] = lock_customers(business, [customer])[customer]
    changes = _cleaned(changes)
    booking = lock_booking(business, branch, key)
    if changes.keys() - MAY_CHANGE[booking.status]:
        raise _cannot_change(booking)
    if pieces and booking.status not in TAKES_PIECES:
        raise _cannot_change(booking)

    lines = _lines_of(booking)
    items = lock_items(business, lines.keys() | pieces.keys())
    now = now or timezone.now()
    kept = _Kept(business, by, now)

    before = {box: getattr(booking, box) for box in TYPED}
    for box, value in with_moved_times(booking, changes).items():
        setattr(booking, box, value)
    changed = [box for box in TYPED if getattr(booking, box) != before[box]]
    for box in changed:
        kept.add(booking, box, before[box], getattr(booking, box))
    asks_for = _change_lines(booking, lines, items, pieces, kept)
    there = _change_borrowed(booking, borrowed, kept)
    if asks_for or borrowed:
        # Not when nothing is added, so one that has too many can still be changed.
        _refuse_too_many(
            *(sum(bool(row.pieces) for row in rows) for rows in (lines.values(), there))
        )

    if left_mark is not None and any(row.what == What.PIECES for row in kept.rows):
        # After the changes: the same form sent twice changes nothing, so it is never refused.
        if left_mark != mark_of_what_left([*lines.values(), *there]):
            raise LeftMeanwhile

    has_pieces = any(line.pieces for line in lines.values()) or any(one.pieces for one in there)
    day_is_new = What.FIRST_DAY in changed
    _check(booking, now, is_new=False, day_is_new=day_is_new, has_pieces=has_pieces)
    if changed:
        booking.save(update_fields=changed)
    kept.save()

    if booking.status == Status.ESTIMATE:
        _bring_call_forward(booking)
    else:
        if "back_at" in changed:
            _refuse_a_time_back_that_passed(booking, now)
        # What has passed cannot be asked for: only the time from now on counts (AVAIL-12).
        earlier = max(booking.loading_at, now) < max(before["loading_at"], now)
        more_time = earlier or booking.back_at > before["back_at"]
        if more_time and booking.status == Status.BOOKED:
            _refuse_if_short(booking, now)
        elif asks_for:
            _refuse_if_short(booking, now, only=asks_for)
    return booking, bool(kept.rows)


def _cannot_change(booking):
    said = _("It is %(status)s now, so this cannot be changed.")
    return ValidationError(said % {"status": booking.get_status_display()})


class _Kept:
    """The rows that say what one save changed on its bookings (BOOK-17), written together."""

    def __init__(self, business, by, now):
        self.business, self.by, self.now = business, by, now
        self.rows = []

    def add(self, booking, what, was, is_now, **about):
        self.rows.append(
            BookingChange(
                business=self.business,
                branch_id=booking.branch_id,
                booking=booking,
                what=what,
                old_value=BookingChange.kept(was),
                new_value=BookingChange.kept(is_now),
                made_by=self.by,
                made_at=self.now,
                **about,
            )
        )

    def save(self):
        # not for_branch: each row has the branch of its own booking.
        BookingChange.objects.for_business(self.business).bulk_create(self.rows)


def _change_lines(booking, lines, items, pieces, kept):
    """Puts the new counts on the lines, in `lines` too. Answers with the keys of the items that
    now have more pieces than before."""
    new, changed, taken, more = [], [], [], set()
    for item, edit in pieces.items():
        line = lines.get(item) or BookingLine(
            business=booking.business,
            branch=booking.branch,
            booking=booking,
            item=items[item],
            pieces=0,
            rent=items[item].rent,
        )
        if line.pieces == edit.now:
            # The same form sent twice, or two people who typed the same.
            continue
        if line.pieces != edit.was:
            line.item = items[item]
            taken.append((line, [What.PIECES]))
            continue
        _refuse_less_than_left(line, items[item].name, edit.now)
        if item not in lines:
            new.append(line)
        else:
            changed.append(line)
            if not line.pieces and line.rent != items[item].rent:
                # Put back after it was taken off: it is added again, at the rent of today (BOOK-7).
                kept.add(booking, What.RENT, line.rent, items[item].rent, item=items[item])
                line.rent = items[item].rent
        if edit.now > line.pieces:
            more.add(item)
        kept.add(booking, What.PIECES, line.pieces, edit.now, item=items[item])
        line.pieces = edit.now
        lines[item] = line
    if taken:
        raise ChangedMeanwhile(taken)
    rows = BookingLine.objects.for_business(booking.business).for_branch(booking.branch)
    rows.bulk_create(new)
    rows.bulk_update(changed, ["pieces", "rent"])
    return more


def _refuse_less_than_left(line, name, pieces):
    """The pieces that left are on the truck, so only those that wait can be taken off
    (GODOWN-11)."""
    if pieces < line.pieces_out:
        said = _("%(item)s: %(pieces)s left the godown already, so it cannot be less.")
        left = floatformat(line.pieces_out, "0g")
        raise ValidationError(said % {"item": name, "pieces": left})


def _change_borrowed(booking, borrowed, kept):
    """Adds and changes borrowed items. Answers with all of this booking's, as they are now. Of one
    that has left, or on a booking that is Back or over, only what BOOK-15 allows."""
    there = {one.pk: one for one in _rows_of_borrowed(booking)}
    taken = []
    for key, edit in borrowed.items():
        boxes = _cleaned_borrowed(edit.now)
        one = there.get(key)
        if one is None:
            if not boxes["pieces"]:
                # Taken off again before it was ever saved.
                continue
            if booking.status not in TAKES_PIECES:
                raise _cannot_change(booking)
            there[key], _saved_now = _add_borrowed(booking, key, boxes)
            kept.add(booking, What.PIECES, 0, there[key].pieces, borrowed=there[key])
            continue
        moved = {box: value for box, value in boxes.items() if getattr(one, box) != value}
        if moved and not one.pieces and edit.was.get(What.PIECES):
            # Somebody took it off meanwhile, so nobody would see this change.
            taken.append((one, [What.PIECES]))
            continue
        if clash := [box for box in moved if getattr(one, box) != edit.was.get(box)]:
            taken.append((one, clash))
            continue
        if moved.keys() - may_change_of(booking, one):
            raise _cannot_change(booking)
        for box, value in moved.items():
            kept.add(booking, box, getattr(one, box), value, borrowed=one)
            setattr(one, box, value)
        if moved:
            one.full_clean()
            one.save(update_fields=list(moved))
    if taken:
        raise ChangedMeanwhile(taken)
    return list(there.values())


def may_change_of(booking, one):
    """What of a borrowed item can still change (BOOK-15): once it left, only its cost to us. That
    is on no bill, so it can always, but on a cancelled booking. The form asks this too."""
    if booking.status == Status.CANCELLED:
        return set()
    if one.pieces_out or booking.status not in TAKES_PIECES:
        return {What.COST}
    return TYPED_BORROWED


@transaction.atomic
def give_time_back(business, branch, key, by, *, back_at, now=None):
    """Gives a load that is Out a new expected back time (GODOWN-10). It is a fact: never refused
    because it leaves another booking short (AVAIL-15). Answers with the booking.

    Only for one that is Out: the Godown Manager may do this, and may not change a booking that
    waits (ROLE-45, ROLE-22)."""
    if lock_booking(business, branch, key).status != Status.OUT:
        raise ValidationError(_("It is not Out any more, so it needs no new time back."))
    booking, _changed = change_booking(
        business, branch, key, by, changes={"back_at": back_at}, now=now
    )
    # Also when it is the time that was there, on a page left open too long.
    _refuse_a_time_back_that_passed(booking, now or timezone.now())
    return booking


# ---------------------------------------------------------------------------
# What leaves the godown, comes back and is billed. Mark Out, its undo and the return check are in
# the godown, which keeps each load and each count as a row (apps/godown/services.py), and the final
# bill is in the bills (apps/bills/services.py). Here is what they do to the booking, in the same
# save.


NOTHING_LOADED = gettext_lazy("Nothing is loaded. Type at least one piece that left.")


class LoadChanged(ValidationError):
    """The booking changed after the page of its load was opened, and nothing was saved."""

    def __init__(self):
        super().__init__(
            _("The booking was changed meanwhile, so nothing was saved. Look at the load again.")
        )


class LoadedPart(NamedTuple):
    """The pieces of one line, or of one borrowed item, in a load."""

    of: BookingLine | BorrowedItem
    booked: int
    loaded: int


@transaction.atomic
def lines_leave(booking, by, *, mark, loaded=None, now=None):
    """Keeps on its lines what of a booking has left the godown, and makes it Out. `booking` is
    locked by the caller (lock_booking()).

    `mark` is what the person's page said the load holds (waiting_load()). `loaded` is the pieces
    that really left, by the key of their line or borrowed item; one that is not named left in full.
    The booking keeps those counts (GODOWN-7), and nothing waits after it. The truck is real, so it
    is never refused because pieces are short (GODOWN-8).

    Answers with the parts of the load and the moment it left. No part means that nothing waited:
    the same tap sent twice.
    """
    load = waiting_load(booking.business, booking.branch, booking)
    lock_items(booking.business, [line.item_id for line in load.lines])
    now = now or timezone.now()
    if booking.status not in (Status.BOOKED, Status.OUT):
        said = _("It is %(status)s now, so it cannot be marked Out.")
        raise ValidationError(said % {"status": booking.get_status_display()})
    if not load.parts and booking.status == Status.OUT:
        return [], now
    if mark != load.mark:
        raise LoadChanged
    loaded = loaded or {}
    parts = [
        LoadedPart(part, booked=part.waiting, loaded=loaded.get(part.pk, part.waiting))
        for part in load.parts
    ]
    if not any(part.loaded for part in parts):
        raise ValidationError(NOTHING_LOADED)
    _keep_loaded(booking, by, now, [(one, one.loaded - one.booked, one.loaded) for one in parts])
    if booking.status == Status.BOOKED:
        _move_on(booking, Status.OUT, by, now)
    return parts, now


@transaction.atomic
def lines_never_left(booking, by, parts, *, now=None):
    """Takes back what lines_leave() did for one load, which was marked Out by mistake (GODOWN-9).
    `booking` is locked by the caller, and is Out. Its lines get their earlier pieces back, and what
    was added since then stays. When nothing of it is out any more it is Booked again. It is never
    refused because pieces are short (AVAIL-15). Answers with the moment."""
    # All of its items, because Booked again it holds each of them over another time.
    lock_items(booking.business, _lines_of(booking))
    now = now or timezone.now()
    _keep_loaded(booking, by, now, [(one, one.booked - one.loaded, -one.loaded) for one in parts])
    lines, borrowed = _rows_of_lines(booking), _rows_of_borrowed(booking)
    if not any(rows.filter(pieces_out__gt=0).exists() for rows in (lines, borrowed)):
        _move_on(booking, Status.BOOKED, by, now)
    return now


def comes_back(booking, by, *, now):
    """Makes a booking Back, because everything that left was counted (GODOWN-15). From now on it
    holds nothing itself (AVAIL-3). `booking` and its items are locked by the caller, and it is
    Out."""
    _move_on(booking, Status.BACK, by, now)


def is_billed(booking, by, *, now):
    """Makes a booking Billed, because its final bill was made (BILL-7). `booking` is locked by the
    caller, and it is Back."""
    _move_on(booking, Status.BILLED, by, now)


def is_back_again(booking, by, *, now):
    """Makes a booking Back again, because its final bill was cancelled (BILL-13). `booking` is
    locked by the caller, and it is Billed."""
    _move_on(booking, Status.BACK, by, now)


def _keep_loaded(booking, by, now, moves):
    """Changes the pieces of each part by this many, and those that are out by that many. A count
    that is another one now is kept as a change (BOOK-17)."""
    kept = _Kept(booking.business, by, now)
    for part, more, more_out in moves:
        one, before = part.of, part.of.pieces
        one.pieces += more
        one.pieces_out += more_out
        if more:
            about = {"item": one.item} if _is_line(one) else {"borrowed": one}
            kept.add(booking, What.PIECES, before, one.pieces, **about)
    counts = ["pieces", "pieces_out"]
    parts = [part.of for part, _more, _more_out in moves]
    _rows_of_lines(booking).bulk_update([one for one in parts if _is_line(one)], counts)
    _rows_of_borrowed(booking).bulk_update([one for one in parts if not _is_line(one)], counts)
    kept.save()


def _is_line(part):
    return isinstance(part, BookingLine)


def _rows_of_lines(booking):
    lines = BookingLine.objects.for_business(booking.business).for_branch(booking.branch)
    return lines.filter(booking=booking)


def _rows_of_borrowed(booking):
    borrowed = BorrowedItem.objects.for_business(booking.business).for_branch(booking.branch)
    return borrowed.filter(booking=booking)


def _move_on(booking, status, by, now):
    booking.status = status
    booking.save(update_fields=["status"])
    _keep_status(booking, by, now)


# ---------------------------------------------------------------------------
# Follow-ups


def _open_first_call(booking, now):
    """A new estimate gets its first follow-up by itself (FOLLOW-1)."""
    today = timezone.localdate(now)
    is_near = booking.first_day - today < A_NEAR_EVENT
    call_on = today + (TOMORROW if is_near else FIRST_CALL)
    _follow_up(booking, call_on=min(call_on, booking.first_day)).save()


def _follow_up(booking, **values):
    return FollowUp(business=booking.business, branch=booking.branch, booking=booking, **values)


def _open_calls(booking):
    follow_ups = FollowUp.objects.for_business(booking.business).for_branch(booking.branch)
    return follow_ups.filter(booking=booking, done_at=None)


def _close_call(booking, by, now, said=""):
    """Closes the open follow-up of an estimate: after its call, or because it is booked or
    cancelled (FOLLOW-4)."""
    for follow_up in _open_calls(booking):
        follow_up.said, follow_up.done_by, follow_up.done_at = said, by, now
        follow_up.full_clean()
        follow_up.save(update_fields=["said", "done_by", "done_at"])


def _bring_call_forward(booking):
    """When the event moves before the next call, that call comes on the event's day at the latest
    (FOLLOW-1). After it, nobody would see the call any more (FOLLOW-5)."""
    late = _open_calls(booking).filter(call_on__gt=booking.first_day)
    late.update(call_on=booking.first_day)


@transaction.atomic
def call_again(business, branch, key, follow_up_key, by, *, call_on, said="", now=None):
    """After a call: keeps what the customer said, and when to call again (FOLLOW-2). It closes the
    open follow-up, and opens the next one under the key its form was opened with.

    Answers with the next follow-up and whether this call saved it.
    """
    booking = lock_booking(business, branch, key)
    now = now or timezone.now()
    follow_ups = FollowUp.objects.for_business(business).for_branch(branch)
    if saved := follow_ups.filter(booking=booking, pk=follow_up_key).first():
        return saved, False
    if booking.status != Status.ESTIMATE:
        no_call = _("It is %(status)s now, so there is no call to make.")
        raise ValidationError(no_call % {"status": booking.get_status_display()})
    if call_on < timezone.localdate(now):
        raise ValidationError({"call_on": DAY_PASSED})
    if call_on > booking.first_day:
        raise ValidationError({"call_on": _("Pick a day before the event, or its day.")})
    _close_call(booking, by, now, said=tidy(said))
    return save_once(_follow_up(booking, id=follow_up_key, call_on=call_on), parent="booking")


# ---------------------------------------------------------------------------
# A customer typed twice


@transaction.atomic
def put_together(business, key, right_key, by, *, now=None):
    """Puts a customer that was typed twice together with the right one: all its bookings and homes
    go to that one, whatever their status (CUST-8). Answers with the right one, and whether this
    call did it.

    A home that the right one has too, by the same name and town, is not moved: the bookings take
    the right one's, and it takes the map link when it has none.
    """
    wrong, right, done_now = mark_typed_twice(business, key, right_key, by, now=now)
    if not done_now:
        return right, False
    # not for_branch: a customer books in every branch.
    bookings = Booking.objects.for_business(business).filter(customer=wrong).order_by("pk")
    moved = list(bookings.select_for_update(no_key=True))
    # The homes of both, because a map link can be typed on the right one's at the same moment.
    homes = Venue.objects.for_business(business).filter(customer__in=[wrong, right]).order_by("pk")
    now_at = {
        home.pk: _home_of(right, home)
        for home in homes.select_for_update(no_key=True)
        if home.customer_id == wrong.pk
    }
    kept = _Kept(business, by, wrong.put_together_at)
    for booking in moved:
        kept.add(booking, What.CUSTOMER, wrong, right)
        booking.customer = right
        # The other home reads the same, by its name and town, so no change is kept for it.
        booking.venue_id = now_at.get(booking.venue_id, booking.venue_id)
        booking.save(update_fields=["customer", "venue"])
    kept.save()
    return right, True


def _home_of(right, home):
    """The key of the home that the right customer has instead of this one of the wrong customer:
    the same one, now theirs, or their own by the same name and town (VENUE-2). The homes of both
    are locked, so the map link read here is the one that is there."""
    home.customer = right
    theirs = same_venue(home)
    if theirs is None:
        home.save(update_fields=["customer"])
        return home.pk
    if home.map_link and not theirs.map_link:
        theirs.map_link = home.map_link
        theirs.save(update_fields=["map_link"])
    return theirs.pk


# ---------------------------------------------------------------------------
# The venues

#: The two ways PostgreSQL refuses a second venue with the same name and town.
SAME_VENUE = {"bookings_venue_once", "bookings_venue_home_once"}


class VenueTaken(ValidationError):
    """The same name in the same town is saved already (VENUE-1). `venue` is that one, so the page
    can offer it."""

    def __init__(self, venue):
        super().__init__(
            {"name": _("%(venue)s is saved already. Pick it from the list.") % {"venue": venue}}
        )
        self.venue = venue


@transaction.atomic
def add_venue(business, key, *, name, town, customer=None):
    """Adds a hall or a place, or this customer's own home (VENUE-1, VENUE-2), under the key its
    form was opened with.

    Answers with the venue and whether this call saved it: the same form sent twice adds one. The
    map link is added later, on the venue (VENUE-3).
    """
    if customer is not None:
        customer = lock_customers(business, [customer.pk])[customer.pk]
    venue = Venue(id=key, business=business, name=tidy(name), town=tidy(town), customer=customer)
    try:
        return save_once(venue, parent="customer")
    except (ValidationError, IntegrityError) as refused:
        # Two people can type one venue at the same moment. The model's check before saving then
        # finds nothing, and PostgreSQL refuses the second.
        if isinstance(refused, IntegrityError) and (
            refused.__cause__.diag.constraint_name not in SAME_VENUE
        ):
            raise
        # A venue is never deleted or renamed, so the one that was first is still there.
        if saved := same_venue(venue):
            raise VenueTaken(saved) from None
        raise


@transaction.atomic
def save_map_link(business, key, link):
    """Saves the map link of a venue, so every booking there has it (VENUE-3). Answers with the
    venue."""
    venues = Venue.objects.for_business(business)
    venue = get_object_or_404(venues.select_for_update(no_key=True), pk=key)
    venue.map_link = link
    venue.full_clean()
    venue.save(update_fields=["map_link"])
    return venue
