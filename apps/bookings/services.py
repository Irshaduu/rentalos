"""Changes to the venues: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/bookings.md, Venues.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils.translation import gettext as _

from apps.bookings.models import Venue
from apps.bookings.selectors import same_venue
from apps.businesses.services import save_once
from apps.core.text import tidy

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


def add_venue(business, key, *, name, town, customer=None):
    """Adds a hall or a place, or this customer's own home (VENUE-1, VENUE-2), under the key its
    form was opened with.

    Answers with the venue and whether this call saved it: the same form sent twice adds one. The
    map link is added later, on the venue (VENUE-3).
    """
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
