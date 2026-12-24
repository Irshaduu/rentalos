from django.urls import path

from apps.home import views

app_name = "home"

urlpatterns = [
    path("", views.home, name="home"),
    # A day of the calendar, in ?day=, and one event with its box.
    path("events/", views.day, name="day"),
    path("events/<uuid:key>/", views.event, name="event"),
    path("events/<uuid:key>/map-link/", views.map_link, name="map_link"),
    path("events/<uuid:key>/mark-out/", views.mark_out, name="mark_out"),
    path("availability/", views.availability, name="availability"),
    path("overview/", views.overview, name="overview"),
]
