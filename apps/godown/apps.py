from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class GodownConfig(AppConfig):
    """What the godown does with a booking: its papers are printed, and its load goes out,
    comes back and is counted (docs/rules/godown.md)."""

    name = "apps.godown"
    verbose_name = _("Godown")

    def ready(self):
        from apps.bookings.cards import card_sources
        from apps.godown.cards import (
            borrowed_card,
            delivery_card,
            gone_card,
            sheet_card,
            step_card,
        )
        from apps.godown.holds import gone_holds
        from apps.godown.permissions import PERMISSIONS
        from apps.stock.holds import hold_sources
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
        hold_sources.add(gone_holds)
        for card in (sheet_card, step_card, delivery_card, gone_card, borrowed_card):
            card_sources.add(card)
