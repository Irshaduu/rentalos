from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BillsConfig(AppConfig):
    """The money of a booking (docs/rules/bills.md)."""

    name = "apps.bills"
    verbose_name = _("Bills")

    def ready(self):
        from apps.bills.cards import money_card
        from apps.bills.permissions import PERMISSIONS
        from apps.bills.selectors import paid_on_each
        from apps.bookings.cards import card_sources
        from apps.bookings.paid import paid_sources
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
        card_sources.add(money_card)
        paid_sources.add(paid_on_each)
