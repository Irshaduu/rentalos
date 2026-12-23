from django.urls import path

from apps.stock import views

app_name = "stock"

urlpatterns = [
    path("stock/", views.stock, name="stock"),
    # A new key is made by the page that opens the form, so the same form sent twice saves once
    # (save_once()).
    path("stock/new/<uuid:key>/", views.new_item, name="new_item"),
    path("stock/<uuid:key>/", views.item, name="item"),
    path("stock/<uuid:key>/edit/", views.edit_item, name="edit_item"),
    path("stock/<uuid:key>/count/<uuid:new_key>/", views.count, name="count"),
]
