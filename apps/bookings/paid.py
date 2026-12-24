"""What was paid on a booking so far, which only an app above knows (ADR-0021).

A function takes the business, the branch and the bookings, and gives back an amount by the key of
each booking that has one, with one query. It only reads. Whoever asks looks first if the person may
see money (ROLE-18).
"""

from decimal import Decimal

from apps.core.sources import Sources

paid_sources = Sources()


def paid_so_far(business, branch, bookings):
    """What was paid on each of these bookings, by its key; 0 when nothing was."""
    paid = {booking.pk: Decimal(0) for booking in bookings}
    for source in paid_sources:
        for key, amount in source(business, branch, bookings).items():
            paid[key] += amount
    return paid
