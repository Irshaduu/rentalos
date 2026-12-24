from django.urls import path

from apps.godown import views

app_name = "godown"

urlpatterns = [
    path("godown/", views.godown, name="godown"),
    # The key of the booking.
    path("godown/<uuid:key>/mark-out/", views.mark_out, name="mark_out"),
    # The key of the Out.
    path("godown/outs/<uuid:key>/undo/", views.undo_out, name="undo_out"),
]
