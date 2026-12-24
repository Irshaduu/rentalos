from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class HomeConfig(AppConfig):
    """The pages that look across every part. It only reads (docs/ARCHITECTURE.md, Apps)."""

    name = "apps.home"
    verbose_name = _("Home")

    def ready(self):
        from apps.home.permissions import PERMISSIONS
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
