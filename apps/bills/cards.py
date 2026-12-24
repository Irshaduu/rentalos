"""What the bills add to a booking's page: its Money card (apps/bookings/cards.py, ADR-0021)."""

from apps.bills.selectors import money_of
from apps.bookings.cards import Card


def money_card(booking, user, now):
    """The one card about money. A role that sees no money gets none (ROLE-18)."""
    if not user.has_perm("bookings.see_money"):
        return []
    shows = money_of(booking.business, booking.branch, booking)
    return [Card("bills/_money.html", shows, after_the_pieces=True)]
