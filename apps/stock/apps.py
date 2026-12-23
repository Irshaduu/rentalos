from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class StockConfig(AppConfig):
    """The items the business rents out, how many pieces it owns, and how many are
    available (docs/rules/stock.md, docs/rules/availability.md)."""

    name = "apps.stock"
    verbose_name = _("Stock")

    def ready(self):
        from apps.stock.permissions import PERMISSIONS
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
