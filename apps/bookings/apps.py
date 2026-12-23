from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BookingsConfig(AppConfig):
    """Estimates and bookings, where they happen, and the pages of the customers who make them
    (docs/rules/bookings.md). So far: the venues and the customers' pages."""

    name = "apps.bookings"
    verbose_name = _("Bookings")
