"""Where events happen.

The rules: docs/rules/bookings.md, Venues.
"""

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.businesses.constraints import SameBusiness
from apps.businesses.models import BusinessModel
from apps.core.text import one_spelling
from apps.customers.models import Customer

#: A Google Maps link (VENUE-3): what Share gives on a phone, or the address in a browser. Python
#: and PostgreSQL both read this one line.
MAP_LINK = (
    r"^https://("
    r"maps\.app\.goo\.gl/|goo\.gl/maps/|maps\.google\.(com|co\.in)/|"
    r"(www\.)?google\.(com|co\.in)/maps[/?]"
    r")[!-~]+\Z"
)
NOT_A_MAP_LINK = _("Paste a Google Maps link. In Google Maps, open the place and press Share.")

VENUE_TAKEN = _("This venue is saved already.")


class Venue(BusinessModel):
    """A hall, a place, or a customer's own home: saved once, and picked after (VENUE-1).

    A home belongs to its customer, and is offered on their bookings only (VENUE-2). So two homes
    with the same name in one town never share a map link.
    """

    name = models.CharField(_("name"), max_length=100)
    town = models.CharField(_("town"), max_length=100)
    # Only on a customer's own home.
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("customer"),
    )
    map_link = models.CharField(
        _("map link"),
        max_length=1000,
        blank=True,
        validators=[RegexValidator(MAP_LINK, NOT_A_MAP_LINK)],
    )

    class Meta(BusinessModel.Meta):
        verbose_name = _("venue")
        verbose_name_plural = _("venues")
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("customer", name="bookings_venue_customer_same_business"),
            models.UniqueConstraint(
                one_spelling("name"),
                one_spelling("town"),
                "business",
                condition=Q(customer__isnull=True),
                name="bookings_venue_once",
                violation_error_message=VENUE_TAKEN,
            ),
            models.UniqueConstraint(
                one_spelling("name"),
                one_spelling("town"),
                "customer",
                condition=Q(customer__isnull=False),
                name="bookings_venue_home_once",
                violation_error_message=VENUE_TAKEN,
            ),
            models.CheckConstraint(
                condition=Q(map_link="") | Q(map_link__regex=MAP_LINK),
                name="bookings_venue_map_link_is_google_maps",
                violation_error_message=NOT_A_MAP_LINK,
            ),
        ]

    def __str__(self):
        return f"{self.name}, {self.town}"
