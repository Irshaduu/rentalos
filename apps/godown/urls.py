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
]
