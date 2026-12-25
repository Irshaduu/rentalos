"""What the godown adds to a booking's page (apps/bookings/cards.py, ADR-0021). At the step where
the booking is: a Loading Sheet that is not right any more, the next step, and the delivery list.
Below: what is missing or broken, and what was borrowed, until its owner has it again."""

import uuid
from dataclasses import dataclass, field

from apps.bookings.cards import Card
from apps.bookings.models import HOLDING, Status
from apps.bookings.selectors import WaitingLoad, waiting_load
from apps.godown.models import Out
from apps.godown.selectors import (
    Gone,
    NextStep,
    came_back_of,
    gone_of,
    last_check,
    last_out,
    next_steps,
    old_sheets,
    times_given_back,
    to_give_back,
    why_no_count,
    why_no_damage_bill,
)


@dataclass(frozen=True)
class GodownStep:
    step: NextStep
    #: What a second trip holds, line by line. None when none waits.
    second_trip: WaitingLoad | None
    #: The load that can be undone. None before the first one left.
    last_out: Out | None


def sheet_card(booking, user, now):
    """For every role: who changed the booking then knows that the godown holds an older paper
    (GODOWN-5)."""
    old = old_sheets(booking.business, booking.branch, [booking])
    return [Card("godown/_old_sheet.html", one, at_the_step=True) for one in old.values()]


def step_card(booking, user, now):
    """The template shows each role only its own doors. A person with none of them gets no card, but
    for a second trip that waits: that is said to everybody, or the booking reads as if all of it
    has left (GODOWN-11)."""
    if booking.status == Status.BACK:
        return _count_again(booking, user)
    is_out = booking.status == Status.OUT
    may_do_it = user.has_perm("godown.mark_out") or user.has_perm("godown.check_return")
    may_act = may_do_it or (is_out and user.has_perm("bookings.give_time_back"))
    if booking.status not in HOLDING or not (may_act or is_out):
        return []
    place = (booking.business, booking.branch)
    step = next_steps(*place, [booking], now)[booking.pk]
    if not (may_act or step.is_second):
        return []
    shown = GodownStep(
        step=step,
        second_trip=waiting_load(*place, booking) if step.is_second else None,
        last_out=last_out(*place, booking) if is_out else None,
    )
    return [Card("godown/_next_step.html", shown, at_the_step=True)]


def _count_again(booking, user):
    """A booking that is Back can be counted again, while nothing stands in the way (GODOWN-17).
    One with no count, moved there by hand, has none to do again."""
    place = (booking.business, booking.branch)
    if not user.has_perm("godown.check_return"):
        return []
    last = last_check(*place, booking)
    if last is None or why_no_count(*place, booking):
        return []
    return [Card("godown/_count_again.html", last, at_the_step=True)]


def delivery_card(booking, user, now):
    """The way to the delivery list, once something of the booking left (PAPER-12)."""
    if not user.has_perm("godown.print_papers"):
        return []
    out = last_out(booking.business, booking.branch, booking)
    return [Card("godown/_delivery_door.html", out, at_the_step=True)] if out else []


@dataclass(frozen=True)
class GonePart:
    gone: Gone
    #: What was marked as come back, or as found, each with its undo.
    came_back: list
    #: Until the final bill. It charges the rest, and then only what is found changes (GODOWN-21).
    can_change: bool
    #: The Missing & Damage bill can be sent (ROLE-31), and what it waits for, if anything.
    has_bill: bool
    bill_waits: str
    #: For the form that the next tap opens. After its save the page has another one.
    new_key: uuid.UUID = field(default_factory=uuid.uuid7)


def gone_card(booking, user, now):
    """What is missing or broken, for every role, with its amounts only for one that sees money
    (ROLE-18)."""
    if booking.status not in (Status.BACK, Status.BILLED):
        return []
    place = (booking.business, booking.branch)
    is_open = booking.status == Status.BACK
    gone = gone_of(*place, booking, with_prices=user.has_perm("bookings.see_money"))
    has_bill = is_open and bool(gone.rows) and user.has_perm("godown.send_damage_bill")
    shown = GonePart(
        gone=gone,
        came_back=came_back_of(*place, booking),
        can_change=is_open,
        has_bill=has_bill,
        bill_waits=why_no_damage_bill(gone) if has_bill else "",
    )
    has_any = shown.gone.rows or shown.gone.charged or shown.came_back
    return [Card("godown/_gone.html", shown)] if has_any else []


@dataclass(frozen=True)
class BorrowedPart:
    #: The borrowed items with pieces that their owner waits for.
    waiting: list
    #: Each time that some were given back, with its undo.
    times: list
    #: For the form that the next tap opens, as on GonePart.
    new_key: uuid.UUID = field(default_factory=uuid.uuid7)


def borrowed_card(booking, user, now):
    """What was borrowed and is not given back to its owner yet (BORROW-4), and what was."""
    if booking.status not in (Status.BACK, Status.BILLED):
        return []
    place = (booking.business, booking.branch)
    borrowed = to_give_back(*place, count__booking=booking)
    shown = BorrowedPart(
        waiting=[one for one in borrowed if one.pieces],
        times=times_given_back(*place, booking) if borrowed else [],
    )
    return [Card("godown/_borrowed.html", shown)] if shown.waiting or shown.times else []
