from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class UsersConfig(AppConfig):
    """Who signs in, and what each role may do (ADR-0019, ADR-0020)."""

    name = "apps.users"
    verbose_name = _("Users")

    def ready(self):
        # Every app hands its permissions to the one list like this (ADR-0020).
        from apps.users.permissions import PERMISSIONS
        from apps.users.roles import add_permissions

        add_permissions(self.label, PERMISSIONS)
