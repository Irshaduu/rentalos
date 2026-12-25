"""Changes in the godown: a Loading Sheet is printed, a load leaves, comes back and is counted, and
what was gone from it comes back later, or is charged on the final bill (docs/ARCHITECTURE.md).

The rules: docs/rules/godown.md. The booking keeps what left, and that it is Back, in the same save,
through the services of `bookings` (lines_leave(), lines_never_left() and comes_back()). Every
service here locks the booking first, so two of one booking never meet. Locks are taken in one order
for the whole system (CONTRIBUTING.md).
"""

import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bookings.models import BookingLine, Status
from apps.bookings.services import (
    LoadChanged,
    LoadedPart,
    comes_back,
    lines_leave,
    lines_never_left,
    lock_booking,
)
from apps.businesses.services import save_once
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
from apps.godown.selectors import (
    charges_of,
    find_borrowed,
    find_given_back,
    find_gone,
    find_out,
    find_step,
    found_of,
    gone_now,
    gone_of,
    last_out,
    lines_of_out,
    load_to_count,
    loading_sheet,
    pieces_of_stock,
    price_of_borrowed,
    saved_check,
    saved_given_back,
    steps_sent_with,
    still_charged,
    still_missing,
    to_give_back,
    why_no_count,
)
from apps.stock.models import Why
from apps.stock.selectors import look_at_count
from apps.stock.services import count_by_itself, lock_items

#: How long a used key still means the same tap: a double tap, or a second try on a weak signal.
SAME_TAP = timedelta(minutes=1)

COUNTED_AGAIN = gettext_lazy("It was counted again meanwhile. Look at what is missing now.")


@transaction.atomic
def print_sheet(business, branch, key, print_key, by, *, now=None):
    """Keeps one print of the Loading Sheet of the load that waits, as it is now, and answers with
    it (GODOWN-5). None when nothing waits: the load left, or it was never booked.

    `print_key` comes from the page. The same tap sent twice gets the print it made. A page can also
    stay open after its print, and its key is used then. A later tap on it is a print of its own,
    and so is one after the sheet changed, or after another person printed it.
    """
    # So the sheet cannot change between this look and the row that says what it held.
    booking = lock_booking(business, branch, key)
    sheet = loading_sheet(business, branch, booking)
    if sheet is None:
        return None
    one = SheetPrint(
        id=print_key,
        business=business,
        branch=branch,
        booking=booking,
        trip=sheet.trip,
        copy=sheet.next_copy,
        mark=sheet.mark,
        made_by=by,
        made_at=now or timezone.now(),
    )
    saved, saved_now = save_once(one, parent="booking")
    if saved_now:
        return saved
    # Always the last print, never the one that has this key: an older one can hold the same as the
    # sheet does now, with a wrong Copy 2 printed after it.
    last = sheet.last
    if last and not sheet.is_old and last.made_by == by and one.made_at - last.made_at < SAME_TAP:
        return last
    one.pk = uuid.uuid7()
    return save_once(one, parent="booking")[0]


@transaction.atomic
def mark_out(business, branch, key, by, *, mark, loaded=None, now=None):
    """Marks the load of a booking Out, in one step (GODOWN-6): the first one, or a second trip
    (GODOWN-11). `loaded` is the pieces that really left, by the key of their line or borrowed item,
    where they are not those that waited (GODOWN-7). `mark` is what the person's page said the load
    holds (waiting_load()).

    Answers with the Out, and whether this call made it: a second tap finds nothing that waits, and
    gets the load that left.
    """
    booking = lock_booking(business, branch, key)
    parts, now = lines_leave(booking, by, mark=mark, loaded=loaded, now=now)
    if not parts:
        return last_out(business, branch, booking), False
    place = {"business": business, "branch": branch}
    out = Out(**place, booking=booking, made_by=by, made_at=now)
    out.full_clean()
    out.save()
    lines = [
        OutLine(
            **place,
            out=out,
            **_about(part.of),
            booked=part.booked,
            loaded=part.loaded,
        )
        for part in parts
    ]
    OutLine.objects.for_business(business).for_branch(branch).bulk_create(lines)
    return out, True


@transaction.atomic
def undo_out(business, branch, key, by, *, now=None):
    """Undoes a wrong Mark Out: only the last one, and only until the return check (GODOWN-9). `key`
    is the Out's. Answers with it, and whether this call did it."""
    booking = lock_booking(business, branch, find_out(business, branch, key).booking_id)
    # Read again: another tap can have undone it while this one waited.
    out = find_out(business, branch, key)
    out.booking = booking
    if out.undone_at:
        return out, False
    if booking.status != Status.OUT:
        said = _("It is %(status)s now, so this cannot be undone any more.")
        raise ValidationError(said % {"status": booking.get_status_display()})
    if out != last_out(business, branch, booking):
        raise ValidationError(_("Another load left after this one. Undo that one first."))
    parts = [
        LoadedPart(line.part, booked=line.booked, loaded=line.loaded)
        for line in lines_of_out(business, branch, out)
    ]
    out.undone_at = lines_never_left(booking, by, parts, now=now)
    out.undone_by = by
    out.full_clean()
    out.save(update_fields=["undone_by", "undone_at"])
    return out, True


def _about(part):
    """The link of a row to its part of a load."""
    return {"line" if isinstance(part, BookingLine) else "borrowed": part}


# ---------------------------------------------------------------------------
# The return check


class CountedMeanwhile(ValidationError):
    """Somebody else counted this booking after the page of this count was opened. Nothing was
    saved."""

    def __init__(self, last):
        said = _(
            "%(who)s counted it meanwhile, at %(time)s, so this count was not saved. Save it once "
            "more only to put it in the place of that one."
        )
        time = date_format(timezone.localtime(last.made_at), "g:i A")
        super().__init__(said % {"who": last.made_by.shown_name(), "time": time})


@transaction.atomic
def check_return(business, branch, booking_key, key, by, *, counts, after="", now=None):
    """Saves the count of everything that came back, under the key its page was opened with, and
    makes the booking Back (GODOWN-15). Every other piece is available again at once. `counts` is a
    Counted for each line and borrowed item, by its key. `after` is the last count that the page
    knew (LoadToCount).

    Counted again, the new count takes the place of the one before (GODOWN-17). Answers with the
    count, and whether this call saved it.
    """
    booking = lock_booking(business, branch, booking_key)
    if saved := saved_check(business, branch, booking, key):
        return saved, False
    if refused := why_no_count(business, branch, booking):
        raise ValidationError(refused)
    load = load_to_count(business, branch, booking)
    if after != load.after:
        # With no count yet, the page named one that never was.
        raise CountedMeanwhile(load.last) if load.last else LoadChanged
    if {part.pk: part.pieces_out for part in load.parts} != {
        part: count.sent for part, count in counts.items()
    }:
        raise LoadChanged
    if load.last:
        _refuse_less_than_given_back(business, branch, booking, counts)
    items = lock_items(business, [line.item_id for line in load.lines])
    now = now or timezone.now()

    if load.last:
        load.last.replaced_at = now
        load.last.save(update_fields=["replaced_at"])
    place = {"business": business, "branch": branch}
    check, _saved_now = save_once(
        ReturnCheck(id=key, **place, booking=booking, made_by=by, made_at=now), parent="booking"
    )
    lines, gone = [], []
    for part in load.parts:
        count = counts[part.pk]
        about = {**place, "count": check, **_about(part)}
        lines.append(ReturnLine(**about, **count._asdict()))
        # What one costs today, so the list that the office sends and the bill say the same
        # (GODOWN-16).
        price = items[part.item_id].purchase_price if isinstance(part, BookingLine) else None
        gone += [
            GonePieces(**about, kind=kind, pieces=pieces, price=price)
            for kind, pieces in (
                (GoneKind.MISSING, count.missing),
                (GoneKind.BROKEN, count.broken),
            )
            if pieces
        ]
    ReturnLine.objects.for_business(business).for_branch(branch).bulk_create(lines)
    GonePieces.objects.for_business(business).for_branch(branch).bulk_create(gone)
    if booking.status == Status.OUT:
        comes_back(booking, by, now=now)
    return check, True


def _refuse_less_than_given_back(business, branch, booking, counts):
    """A borrowed piece that its owner has again did come back whole, so a new count never says
    less."""
    for one in to_give_back(business, branch, count__booking=booking):
        count = counts[one.borrowed.pk]
        if count.back - count.broken < one.given_back:
            said = _(
                "%(item)s: %(pieces)s went back to their owner already, so at least as many came "
                "back whole. If they did not, undo that first."
            )
            given = floatformat(one.given_back, "0g")
            raise ValidationError(said % {"item": one.borrowed.name, "pieces": given})


# ---------------------------------------------------------------------------
# Missing pieces that come back


@transaction.atomic
def came_back(business, branch, gone_key, key, by, *, whole, broken, now=None):
    """Marks missing pieces as come back, some or all: the whole ones are Recovered and available
    again, the broken ones are Broken (GODOWN-19). `gone_key` is the row of missing pieces, and
    `key` the one its form was opened with. Answers with the steps, and whether this call saved
    them."""
    booking = lock_booking(business, branch, find_gone(business, branch, gone_key).count.booking_id)
    # Read again: another save can have changed it while this one waited.
    row = find_gone(business, branch, gone_key)
    if saved := steps_sent_with(business, branch, key):
        if saved[0].gone_id != row.pk:
            raise Http404
        return saved, False
    _refuse_a_used_key(key)
    missing = still_missing(business, branch, row)
    if missing is None:
        raise ValidationError(COUNTED_AGAIN)
    _refuse_after_the_bill(booking)
    if not whole + broken:
        raise ValidationError(_("Type at least one piece."))
    if whole + broken > missing:
        raise ValidationError(_only_missing(missing))
    _lock_item_of(row)
    now = now or timezone.now()
    steps = []
    for step, pieces in ((Step.CAME_BACK_WHOLE, whole), (Step.CAME_BACK_BROKEN, broken)):
        if pieces:
            steps.append(_step(row, step, pieces, key, by, now))
    return steps, True


def _refuse_a_used_key(key):
    """An address can be typed by hand. Its key is a UUID7, as ours are (ADR-0008), and no form of
    another branch or business used it before."""
    # not for_business: a key is unique across businesses, and no page ever gives one twice.
    if key.version != 7 or GoneStep.objects.filter(send_key=key).exists():
        raise Http404


def _step(row, step, pieces, key, by, now):
    """The one place that writes what happened to gone pieces."""
    one = GoneStep(
        business=row.business,
        branch=row.branch,
        gone=row,
        step=step,
        pieces=pieces,
        send_key=key,
        made_by=by,
        made_at=now,
    )
    one.full_clean()
    one.save()
    return one


def _only_missing(missing):
    if not missing:
        return _("None of these is missing any more.")
    return _("Only %(pieces)s missing.") % {"pieces": floatformat(missing, "0g")}


def _refuse_after_the_bill(booking):
    """What is gone was charged by then (GODOWN-20)."""
    if booking.status != Status.BACK:
        said = _("It is %(status)s now, so this cannot be changed.")
        raise ValidationError(said % {"status": booking.get_status_display()})


def _lock_item_of(row):
    """A booking that waits for these pieces then sees them come or go."""
    if row.line:
        lock_items(row.business, [row.line.item_id])


@transaction.atomic
def undo_came_back(business, branch, key, by, *, now=None):
    """Undoes a wrong tap: the pieces are missing again (GODOWN-24), or charged again and out of the
    stock when they were marked as found (GODOWN-21). `key` is one step's, and everything that its
    form saved is undone with it. It is refused while fewer whole pieces are in the godown than it
    takes. Answers with those steps, and whether this call did it."""
    found = find_step(business, branch, key)
    booking = lock_booking(business, branch, found.gone.count.booking_id)
    # Read again: another tap can have undone them while this one waited.
    steps = steps_sent_with(business, branch, found.send_key)
    if steps[0].undone_at:
        return steps, False
    # Found pieces are charged on a bill that counts: its cancel makes them come back whole.
    is_found = steps[0].step == Step.FOUND
    if not is_found:
        _refuse_after_the_bill(booking)
    row = steps[0].gone
    whole = sum(one.pieces for one in steps if one.step in (Step.CAME_BACK_WHOLE, Step.FOUND))
    if row.borrowed:
        _refuse_if_given_back(business, branch, booking, row.borrowed, whole)
    _lock_item_of(row)
    now = now or timezone.now()
    if row.line:
        _refuse_if_out_again(booking, row.line.item, whole, now)
        if is_found:
            _move_count(booking, {row.line.item: -whole}, Why.CHARGED, by, now)
    for one in steps:
        _undo(one, by, now)
    return steps, True


def _refuse_if_out_again(booking, item, pieces, now):
    """Pieces that are out or gone again by now really came back: only those that are in the godown
    can have been a wrong tap (STOCK-9). It looks at this moment only, so once they are back in the
    godown the undo goes through. The item is locked by the caller."""
    look = look_at_count(
        booking.business, booking.branch, item, pieces=pieces, taking=True, now=now
    )
    if look.too_many:
        said = _("Only %(pieces)s of them are in the godown now, so this cannot be undone.")
        here = floatformat(look.standing.in_godown, "0g")
        raise ValidationError(said % {"pieces": here})


def _move_count(booking, moves, why, by, now):
    """The count change says for which booking it is, because a person who reads the item's changes
    asks that first."""
    if not moves:
        return
    note = _("Booking %(number)s") % {"number": booking.number}
    count_by_itself(booking.business, booking.branch, moves, why, by, note=note, now=now)


def _undo(row, by, now):
    row.undone_by, row.undone_at = by, now
    row.full_clean()
    row.save(update_fields=["undone_by", "undone_at"])


def _refuse_if_given_back(business, branch, booking, borrowed, pieces):
    """A borrowed piece that its owner has again cannot be missing."""
    (one,) = to_give_back(business, branch, count__booking=booking, borrowed=borrowed)
    if pieces > one.pieces:
        raise ValidationError(_("They went back to their owner already. Undo that first."))


# ---------------------------------------------------------------------------
# The final bill. It is made and cancelled in the app above (apps/bills/services.py). Here is what
# that does to the pieces that are gone, in the same save.


def lock_gone(booking):
    """The missing and broken pieces of a booking that are still open, with their prices. Their
    items are locked until the transaction ends, so no price and no count changes under the bill.
    `booking` is locked by the caller."""
    place = (booking.business, booking.branch)
    lock_items(booking.business, [item.pk for item in gone_of(*place, booking).taken])
    # Read again: a purchase price can have changed while this waited.
    return gone_of(*place, booking, with_prices=True)


def charge_gone(booking, gone, key, by, *, now):
    """Marks everything that is still open as charged, and takes it out of the stock (BILL-10). A
    borrowed piece was never in it (GODOWN-23). `gone` comes from lock_gone(), and `key` is the
    final bill's."""
    # Row by row: `gone` says each kind of a line once, and that can be of two rows.
    for one in gone_now(booking.business, booking.branch, count__booking=booking):
        if one.missing + one.broken:
            _step(one.row, Step.CHARGED, one.missing + one.broken, key, by, now)
    moves = {item: -taken for item, taken in gone.taken.items()}
    _move_count(booking, moves, Why.CHARGED, by, now)


def open_gone_again(booking, by, *, now):
    """Undoes the charge, because the final bill was cancelled (BILL-13): what it charged is open
    again and back in the count. A piece that was found meanwhile is in the count already, and comes
    back whole instead. `booking` is locked by the caller."""
    place = (booking.business, booking.branch)
    back = pieces_of_stock(gone_of(*place, booking).charged)
    lock_items(booking.business, [item.pk for item in back])
    now = now or timezone.now()
    _move_count(booking, back, Why.BILL_CANCELLED, by, now)
    for charge in charges_of(*place, booking):
        _undo(charge, by, now)
    for found in found_of(*place, booking).select_related("gone", "made_by"):
        _undo(found, by, now)
        # With who found it and when, for the list of what came back later.
        whole = (Step.CAME_BACK_WHOLE, found.pieces, uuid.uuid7())
        _step(found.gone, *whole, found.made_by, found.made_at)
    return now


@transaction.atomic
def mark_found(business, branch, gone_key, key, by, *, pieces, now=None):
    """Marks charged pieces as found after the final bill (GODOWN-21): they are in the stock again,
    and the charge stays. `gone_key` is the row of missing pieces, and `key` the one its form was
    opened with. Answers with the step, and whether this call saved it."""
    booking = lock_booking(business, branch, find_gone(business, branch, gone_key).count.booking_id)
    # Read again: another save can have changed it while this one waited.
    row = find_gone(business, branch, gone_key)
    if saved := steps_sent_with(business, branch, key):
        if saved[0].gone_id != row.pk:
            raise Http404
        return saved[0], False
    _refuse_a_used_key(key)
    if booking.status != Status.BILLED:
        said = _("It is %(status)s now, with no final bill. Mark them as come back.")
        raise ValidationError(said % {"status": booking.get_status_display()})
    charged = still_charged(business, branch, row)
    if charged is None:
        raise ValidationError(COUNTED_AGAIN)
    if pieces > charged:
        raise ValidationError({"pieces": _only_charged(charged)})
    _lock_item_of(row)
    now = now or timezone.now()
    step = _step(row, Step.FOUND, pieces, key, by, now)
    if row.line:
        _move_count(booking, {row.line.item: pieces}, Why.CAME_BACK, by, now)
    return step, True


def _only_charged(charged):
    if not charged:
        return _("None of these is missing any more.")
    return _("Only %(pieces)s charged and not found yet.") % {"pieces": floatformat(charged, "0g")}


# ---------------------------------------------------------------------------
# A borrowed item


@transaction.atomic
def give_back(business, branch, borrowed_key, key, by, *, pieces, now=None):
    """Marks pieces of a borrowed item as given back to their owner (BORROW-4), under the key the
    form was opened with. Answers with it, and whether this call saved it."""
    borrowed = find_borrowed(business, branch, borrowed_key)
    booking = lock_booking(business, branch, borrowed.booking_id)
    if saved := saved_given_back(business, branch, borrowed, key):
        return saved, False
    left = _left_to_give_back(business, branch, booking, borrowed)
    if pieces > left:
        raise ValidationError({"pieces": _only_to_give_back(left)})
    now = now or timezone.now()
    return save_once(
        GivenBack(
            id=key,
            business=business,
            branch=branch,
            borrowed=borrowed,
            pieces=pieces,
            made_by=by,
            made_at=now,
        ),
        parent="borrowed",
    )


def _left_to_give_back(business, branch, booking, borrowed):
    """Nothing before the return check: then nobody knows how many came back."""
    found = to_give_back(business, branch, count__booking=booking, borrowed=borrowed)
    return sum(one.pieces for one in found)


def _only_to_give_back(left):
    if not left:
        return _("None is left to give back.")
    return _("Only %(pieces)s left to give back.") % {"pieces": floatformat(left, "0g")}


@transaction.atomic
def undo_give_back(business, branch, key, by, *, now=None):
    """Undoes a wrong tap: the pieces wait to be given back again. Answers with it, and whether this
    call did it."""
    lock_booking(business, branch, find_given_back(business, branch, key).borrowed.booking_id)
    # Read again: another tap can have undone it while this one waited.
    given = find_given_back(business, branch, key)
    if given.undone_at:
        return given, False
    _undo(given, by, now or timezone.now())
    return given, True


@transaction.atomic
def set_borrowed_price(business, branch, borrowed_key, by, *, price, now=None):
    """Keeps what one piece of a borrowed item costs when it is missing or broken, from the return
    check until the final bill (GODOWN-23). Answers with the borrowed item, and whether the price is
    a new one."""
    borrowed = find_borrowed(business, branch, borrowed_key)
    _refuse_after_the_bill(lock_booking(business, branch, borrowed.booking_id))
    if price == price_of_borrowed(business, branch, borrowed):
        return borrowed, False
    typed = BorrowedPrice(
        business=business,
        branch=branch,
        borrowed=borrowed,
        price=price,
        made_by=by,
        made_at=now or timezone.now(),
    )
    typed.full_clean()
    typed.save()
    return borrowed, True
