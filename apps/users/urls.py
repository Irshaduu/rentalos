from django.urls import path

from apps.users import views

app_name = "users"

urlpatterns = [
    path("", views.start, name="start"),
    path("sign-in/", views.sign_in, name="sign_in"),
    path("sign-in/code/", views.sign_in_code, name="sign_in_code"),
    path("sign-out/", views.sign_out, name="sign_out"),
    path("users/", views.users, name="users"),
    # Each key is a membership's. A new one is made by the page that opens the form, so the same
    # form sent twice saves once (save_once()).
    path("users/new/<uuid:key>/", views.new_user, name="new"),
    path("users/<uuid:key>/", views.user_box, name="user"),
    path("users/<uuid:key>/edit/", views.edit_user, name="edit"),
    path("users/<uuid:key>/code/<uuid:new_key>/", views.make_code, name="code"),
    path("users/<uuid:key>/turn-off/", views.turn_off, name="turn_off"),
    path("users/<uuid:key>/turn-on/", views.turn_on, name="turn_on"),
    path("business-details/", views.business_details, name="business_details"),
    # The key is that of one save of the details.
    path("business-details/<uuid:key>/logo/", views.logo, name="logo"),
]
