"""The balance of a booking, which only an app above knows (ADR-0021).

A function takes the business, the branch and some bookings, and gives back the balance of each one
that has a final bill, by its key: above 0 is still to pay, and below 0 is to give back (BILL-17,
BILL-21). It only reads, with the same queries however many bookings there are. Whoever asks looks
first if the person may see money (ROLE-18).
"""

from apps.bookings.models import Status
from apps.core.sources import Sources

balance_sources = Sources()


def balances_of(business, branch, bookings):
    """The balance of each of these that is Billed, by its key. The others have none yet."""
    billed = [booking for booking in bookings if booking.status == Status.BILLED]
    if not billed:
        return {}
    return {
        key: balance
        for source in balance_sources
        for key, balance in source(business, branch, billed).items()
    }
