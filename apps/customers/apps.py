from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class CustomersConfig(AppConfig):
    """The event companies and direct parties who book (docs/rules/bookings.md, Customers). Their
    pages show bookings, so those are in the app bookings."""

    name = "apps.customers"
    verbose_name = _("Customers")

    def ready(self):
        from apps.customers.permissions import PERMISSIONS
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
