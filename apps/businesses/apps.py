from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BusinessesConfig(AppConfig):
    """The business, its branches and godowns, and the base of every business record
    (ADR-0014)."""

    name = "apps.businesses"
    verbose_name = _("Businesses")
