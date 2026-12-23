"""Whoever books: an event company or a direct party.

The rules: docs/rules/bookings.md, Customers.
"""

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.businesses.models import BusinessModel
from apps.core.phones import PhoneField, in_kept_form

PHONE_TAKEN = _("Another customer has this phone number.")


class Kind(models.TextChoices):
    COMPANY = "company", _("Event company")
    PARTY = "party", _("Direct party")


class Customer(BusinessModel):
    """A customer, added once and picked after (CUST-1). Never deleted (CUST-7). Two may have the
    same name (CUST-3), but never the same phone number (CUST-2)."""

    name = models.CharField(_("name"), max_length=100)
    kind = models.CharField(_("who books"), max_length=20, choices=Kind)
    phone = PhoneField(_("phone"), blank=True)
    place = models.CharField(_("place"), max_length=100, blank=True)

    class Meta(BusinessModel.Meta):
        verbose_name = _("customer")
        verbose_name_plural = _("customers")
        constraints = [
            *BusinessModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["business", "phone"],
                condition=~Q(phone=""),
                name="customers_customer_phone_once",
                violation_error_message=PHONE_TAKEN,
            ),
            models.CheckConstraint(
                condition=in_kept_form("phone"), name="customers_customer_phone_kept_form"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=Kind.values), name="customers_customer_kind_known"
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def name_and_place(self):
        """The name with its place, for a line that names one customer: two may have the same
        name (CUST-3)."""
        return f"{self.name}, {self.place}" if self.place else self.name
