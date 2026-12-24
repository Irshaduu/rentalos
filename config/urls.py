"""Every address of the site. Each app adds its own pages with include()."""

from django.contrib import admin
from django.urls import include, path

from config.health import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health, name="health"),
    path("", include("apps.users.urls")),
    path("", include("apps.stock.urls")),
    path("", include("apps.bookings.urls")),
    path("", include("apps.godown.urls")),
    path("", include("apps.bills.urls")),
    path("", include("apps.home.urls")),
]
