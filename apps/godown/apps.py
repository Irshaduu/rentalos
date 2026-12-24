from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class GodownConfig(AppConfig):
    """What the godown does with a booking: its papers are printed, and its load goes out
    (docs/rules/godown.md)."""

    name = "apps.godown"
    verbose_name = _("Godown")

    def ready(self):
        from apps.bookings.cards import card_sources
        from apps.godown.cards import delivery_card, sheet_card, step_card
        from apps.godown.permissions import PERMISSIONS
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
        for card in (sheet_card, step_card, delivery_card):
            card_sources.add(card)
