"""Every address of the site. Each app adds its own pages with include()."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from config.health import health

urlpatterns = [
    path("health/", health, name="health"),
    path("", include("apps.home.urls")),
    path("", include("apps.users.urls")),
    path("", include("apps.stock.urls")),
    path("", include("apps.bookings.urls")),
    path("", include("apps.godown.urls")),
    path("", include("apps.bills.urls")),
]

handler400 = "config.refusals.bad_request"
handler404 = "config.refusals.not_found"
handler500 = "config.refusals.server_error"

if settings.ADMIN_IS_ON:
    urlpatterns.append(path("admin/", admin.site.urls))
