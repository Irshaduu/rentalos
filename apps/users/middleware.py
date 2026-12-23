"""Sends a visitor to sign in first, gives each request its business, guards every page
by its mark (ADR-0020), and keeps signed-in pages out of the browser's cache."""

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.utils.translation import gettext_lazy as _

from apps.users.selectors import may_open, membership_of
from apps.users.services import note_visit


def to_sign_in(request):
    """The way to the sign-in page, and back to this page after it (SIGN-28).

    A POST means the person was saving something when their session ended. The sign-in
    page then says that it was not saved.

    A page of the Django admin goes to the admin's own sign-in page, the only one that
    takes the developer's password (SIGN-34).
    """
    if request.method == "POST":
        messages.warning(
            request,
            _("You were signed out, so your last change was not saved. Sign in, then do it again."),
        )
    login_url = reverse("admin:login") if in_the_admin(request) else None
    return redirect_to_login(request.get_full_path(), login_url)


def in_the_admin(request):
    return "admin" in request.resolver_match.app_names


class SignInRequiredMiddleware(LoginRequiredMiddleware):
    """Django's own "sign in first", for every view not marked @login_not_required."""

    def handle_no_permission(self, request, view_func):
        return to_sign_in(request)


class BusinessMiddleware:
    """Finds each request's business once, and lets in only whom the page's mark allows.

    It sets request.membership, request.business and request.branch. A view passes the
    business, and its branch, by hand to every selector and service (ADR-0014). All
    three are None on a public page and in the Django admin, which never need one.

    It runs after SignInRequiredMiddleware, so a visitor is already on their way to
    sign in.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.membership = request.business = request.branch = None
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        public = not getattr(view_func, "login_required", True)
        # The admin has its own check, and the developer is never a member (SIGN-34).
        if public or in_the_admin(request):
            return None

        membership = membership_of(request.user)
        if membership is None and not request.user.is_developer:
            # Turned off: signed out here, on every device in turn (SIGN-33).
            logout(request)
            return to_sign_in(request)
        # No reason is given, so the page says "Not open to your role" (ROLE-10).
        if not may_open(request.user, view_func):
            raise PermissionDenied

        request.membership = membership
        request.business = membership.business
        request.branch = membership.branch
        note_visit(membership)
        return None


class NoStoreMiddleware:
    """Tells the browser never to keep a page it shows to a signed-in person.

    A lesson of an earlier project: after signing out on a shared laptop, Back
    showed a customer's bill again, from the browser's memory. A page the
    browser never kept cannot come back. Pages for visitors hold nothing
    private, so they are left alone.

    It reads request.user, so it runs after AuthenticationMiddleware.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.user.is_authenticated:
            add_never_cache_headers(response)
        return response
