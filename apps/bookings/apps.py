from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BookingsConfig(AppConfig):
    """Estimates and bookings, where they happen, and the pages of the customers who make them
    (docs/rules/bookings.md)."""

    name = "apps.bookings"
    verbose_name = _("Bookings")

    def ready(self):
        from apps.bookings.holds import booking_holds
        from apps.stock.holds import hold_sources

        hold_sources.add(booking_holds)
