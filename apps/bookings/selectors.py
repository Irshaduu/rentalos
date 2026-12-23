"""Reading the venues (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md, Venues.
"""

from django.db.models import Q, Value
from django.db.models.functions import Lower

from apps.bookings.models import Venue
from apps.core.text import one_spelling


def venues_for(business, customer=None):
    """The venues to pick from on a booking of this customer: every hall and place, and their own
    homes, never another customer's (VENUE-2). With no customer yet, no home at all."""
    theirs = Q(customer=None)
    if customer is not None:
        theirs |= Q(customer=customer)
    venues = Venue.objects.for_business(business).filter(theirs)
    return venues.order_by(Lower("name"), Lower("town"), "pk")


def same_venue(venue):
    """The other venue with this one's name and town, or None: a hall of the business, or a home
    of the same customer (VENUE-1)."""
    others = Venue.objects.for_business(venue.business).exclude(pk=venue.pk)
    return (
        others.filter(customer=venue.customer)
        .alias(name_as_compared=one_spelling("name"), town_as_compared=one_spelling("town"))
        .filter(
            name_as_compared=Lower(Value(venue.name)), town_as_compared=Lower(Value(venue.town))
        )
        .first()
    )
