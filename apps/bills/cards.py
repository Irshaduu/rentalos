"""What the bills add to a booking's page (apps/bookings/cards.py, ADR-0021): the next step of one
that is Back or Billed, and its Money card."""

from apps.bills.selectors import last_cancelled, money_of, money_so_far
from apps.bookings.cards import Card
from apps.bookings.models import Status


def bill_card(booking, user, now):
    """The way to the final bill, for a role that may open it (ROLE-32): to make it, or to see its
    balance and its paper."""
    if not user.has_perm("bills.save_charges"):
        return []
    place = (booking.business, booking.branch)
    if booking.status == Status.BACK:
        before = last_cancelled(*place, booking)
        return [Card("bills/_bill_to_make.html", before, at_the_step=True)]
    if booking.status == Status.BILLED:
        return [Card("bills/_bill_made.html", money_so_far(*place, booking), at_the_step=True)]
    return []


def money_card(booking, user, now):
    """The one card about money. A role that sees no money gets none (ROLE-18)."""
    if not user.has_perm("bookings.see_money"):
        return []
    shows = money_of(booking.business, booking.branch, booking)
    return [Card("bills/_money.html", shows, after_the_pieces=True)]
