from django.urls import path

from apps.bills import account_views, bill_views, views

app_name = "bills"

urlpatterns = [
    # The key of the booking. The bill gets a new one from the box that asks before it is made.
    path("bookings/<uuid:key>/final-bill/", bill_views.final_bill, name="final_bill"),
    path(
        "bookings/<uuid:key>/final-bill/<uuid:new_key>/make/",
        bill_views.make_final_bill,
        name="make_final_bill",
    ),
    # The key of the bill.
    path("bookings/final-bills/<uuid:key>/", bill_views.cancelled_bill, name="cancelled_bill"),
    path("bookings/final-bills/<uuid:key>/file/", bill_views.bill_file, name="bill_file"),
    path(
        "bookings/final-bills/<uuid:key>/cancel/",
        bill_views.cancel_final_bill,
        name="cancel_final_bill",
    ),
    # The new key is made by the page that opens the box, so the same form sent twice saves once
    # (docs/ARCHITECTURE.md, Saving once).
    path("bookings/<uuid:key>/add-payment/<uuid:new_key>/", views.add_payment, name="add_payment"),
    path(
        "bookings/payments/<uuid:key>/correct/<uuid:new_key>/",
        views.correct_payment,
        name="correct_payment",
    ),
    path(
        "bookings/<uuid:key>/money-to-give-back/<uuid:new_key>/",
        views.money_to_give_back,
        name="money_to_give_back",
    ),
    # The key of money that was given back, kept or moved.
    path(
        "bookings/payments/<uuid:key>/take-back/<uuid:new_key>/",
        views.correct_taken,
        name="correct_taken",
    ),
    path("accounts/", account_views.accounts, name="accounts"),
    path("accounts/payments/", account_views.payments, name="payments"),
    path("accounts/payments/file/", account_views.payments_file, name="payments_file"),
]
