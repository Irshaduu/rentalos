from django.urls import path

from apps.bookings import views

app_name = "bookings"

urlpatterns = [
    path("customers/", views.customers, name="customers"),
    # A new key is made by the page that opens the form, so the same form sent twice saves once
    # (save_once()).
    path("customers/new/<uuid:key>/", views.new_customer, name="new_customer"),
    path("customers/<uuid:key>/", views.customer, name="customer"),
    path("customers/<uuid:key>/edit/", views.edit_customer, name="edit_customer"),
]
