from django.urls import path

from apps.bills import views

app_name = "bills"

urlpatterns = [
    # The new key is made by the page that opens the box, so the same form sent twice saves once
    # (docs/ARCHITECTURE.md, Saving once).
    path("bookings/<uuid:key>/add-payment/<uuid:new_key>/", views.add_payment, name="add_payment"),
    path(
        "bookings/payments/<uuid:key>/correct/<uuid:new_key>/",
        views.correct_payment,
        name="correct_payment",
    ),
]
