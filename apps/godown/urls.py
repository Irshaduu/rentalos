from django.urls import path

from apps.godown import views

app_name = "godown"

urlpatterns = [
    path("godown/", views.godown, name="godown"),
    # The key of the booking. A print gets a new one from the page.
    path("godown/<uuid:key>/loading-sheet/", views.loading_sheet, name="loading_sheet"),
    path(
        "godown/<uuid:key>/loading-sheet/<uuid:new_key>/print/",
        views.print_sheet,
        name="print_sheet",
    ),
    path("godown/<uuid:key>/delivery-list/", views.delivery_list, name="delivery_list"),
    path("godown/<uuid:key>/delivery-list/file/", views.delivery_file, name="delivery_file"),
    path("godown/<uuid:key>/mark-out/", views.mark_out, name="mark_out"),
    # The key of the print.
    path("godown/prints/<uuid:key>/", views.sheet_file, name="sheet_file"),
    # The key of the Out.
    path("godown/outs/<uuid:key>/undo/", views.undo_out, name="undo_out"),
    # The key of the booking. The page makes a key for its count, which its form sends along.
    path("godown/<uuid:key>/return-check/", views.return_check, name="return_check"),
    path("godown/<uuid:key>/return-check/<uuid:new_key>/", views.save_count, name="save_count"),
    # The key of the missing pieces, then of one step of them.
    path("godown/gone/<uuid:key>/came-back/<uuid:new_key>/", views.came_back, name="came_back"),
    path("godown/came-back/<uuid:key>/undo/", views.undo_came_back, name="undo_came_back"),
    path("godown/gone/<uuid:key>/found/<uuid:new_key>/", views.found, name="found"),
    # The key of the borrowed item, then of one time that pieces were given back.
    path("godown/borrowed/<uuid:key>/give-back/<uuid:new_key>/", views.give_back, name="give_back"),
    path("godown/given-back/<uuid:key>/undo/", views.undo_give_back, name="undo_give_back"),
    # Under the bookings: the Accountant and the office have no Godown in the menu.
    path("bookings/borrowed/<uuid:key>/price/", views.borrowed_price, name="borrowed_price"),
    # The key of the booking.
    path("bookings/<uuid:key>/missing-and-damage/", views.damage_bill, name="damage_bill"),
    path("bookings/<uuid:key>/missing-and-damage/pdf/", views.damage_file, name="damage_file"),
]
