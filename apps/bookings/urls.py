from django.urls import path

from apps.bookings import views

app_name = "bookings"

urlpatterns = [
    path("bookings/", views.bookings, name="bookings"),
    path("bookings/<uuid:key>/", views.booking, name="booking"),
    path("bookings/<uuid:key>/book/", views.book, name="book"),
    # A new follow-up has a key of its own, made by the page that opens the box.
    path("bookings/<uuid:key>/call-again/<uuid:new_key>/", views.follow_up, name="follow_up"),
    path("bookings/<uuid:key>/cancel/", views.cancel, name="cancel"),
    path("bookings/<uuid:key>/map-link/", views.map_link, name="map_link"),
    path("bookings/<uuid:key>/time-back/", views.time_back, name="time_back"),
    path("customers/", views.customers, name="customers"),
    # A new key is made by the page that opens the form, so the same form sent twice saves once
    # (save_once()).
    path("customers/new/<uuid:key>/", views.new_customer, name="new_customer"),
    path("customers/<uuid:key>/", views.customer, name="customer"),
    path("customers/<uuid:key>/edit/", views.edit_customer, name="edit_customer"),
    path("customers/<uuid:key>/put-together/", views.put_together, name="put_together"),
]
