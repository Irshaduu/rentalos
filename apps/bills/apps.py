from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BillsConfig(AppConfig):
    """The money of a booking (docs/rules/bills.md)."""

    name = "apps.bills"
    verbose_name = _("Bills")

    def ready(self):
        from apps.bills.cards import bill_card, money_card
        from apps.bills.permissions import PERMISSIONS
        from apps.bills.selectors import balance_on_each, paid_on_each
        from apps.bookings.balance import balance_sources
        from apps.bookings.cards import card_sources
        from apps.bookings.paid import paid_sources
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
        card_sources.add(bill_card)
        card_sources.add(money_card)
        paid_sources.add(paid_on_each)
        balance_sources.add(balance_on_each)
