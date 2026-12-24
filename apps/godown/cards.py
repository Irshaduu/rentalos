"""What the godown adds to a booking's page, at the step where the booking is
(apps/bookings/cards.py, ADR-0021): a Loading Sheet that is not right any more, the next step, and
the delivery list."""

from dataclasses import dataclass

from apps.bookings.cards import Card
from apps.bookings.models import HOLDING, Status
from apps.bookings.selectors import WaitingLoad, waiting_load
from apps.godown.models import Out
from apps.godown.selectors import NextStep, last_out, next_steps, old_sheets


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
    """The template shows each role only its own doors. A person with none of them gets no card."""
    is_out = booking.status == Status.OUT
    may_mark = user.has_perm("godown.mark_out")
    may_act = may_mark or (is_out and user.has_perm("bookings.give_time_back"))
    if booking.status not in HOLDING or not may_act:
        return []
    place = (booking.business, booking.branch)
    step = next_steps(*place, [booking], now)[booking.pk]
    shown = GodownStep(
        step=step,
        second_trip=waiting_load(*place, booking) if step.is_second else None,
        last_out=last_out(*place, booking) if is_out else None,
    )
    return [Card("godown/_next_step.html", shown, at_the_step=True)]


def delivery_card(booking, user, now):
    """The way to the delivery list, once something of the booking left (PAPER-12)."""
    if not user.has_perm("godown.print_papers"):
        return []
    out = last_out(booking.business, booking.branch, booking)
    return [Card("godown/_delivery_door.html", out, at_the_step=True)] if out else []
