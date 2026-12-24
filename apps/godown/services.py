"""Changes in the godown: a Loading Sheet is printed, a load leaves, and a wrong Mark Out is undone
(docs/ARCHITECTURE.md).

The rules: docs/rules/godown.md. The booking keeps what left in the same save, through the services
of `bookings` (lines_leave() and lines_never_left()). Locks are taken in one order for the whole
system (CONTRIBUTING.md).
"""

import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.bookings.models import BookingLine, Status
from apps.bookings.services import LoadedPart, lines_leave, lines_never_left, lock_booking
from apps.businesses.services import save_once
from apps.godown.models import Out, OutLine, SheetPrint
from apps.godown.selectors import find_out, last_out, lines_of_out, loading_sheet

#: How long a used key still means the same tap: a double tap, or a second try on a weak signal.
SAME_TAP = timedelta(minutes=1)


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
            **{"line" if isinstance(part.of, BookingLine) else "borrowed": part.of},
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
