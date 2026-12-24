"""Sends a visitor to sign in first, gives each request its business, guards every page
by its mark (ADR-0020), and keeps signed-in pages out of the browser's cache."""

from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_cache_control
from django.utils.translation import gettext_lazy as _

from apps.core.htmx import whole_page_to
from apps.core.pdf import is_download
from apps.users.selectors import may_open, membership_of, on_this_site
from apps.users.services import forget_notices, note_visit

#: How long a browser may keep what it may keep, in seconds.
A_YEAR = 60 * 60 * 24 * 365


def to_sign_in(request):
    """The way to the sign-in page, and back to this page after it (SIGN-28).

    A POST means the person was saving something when their session ended. The sign-in
    page then says that it was not saved.

    The Sign out page has nothing to save and nothing to come back to, so somebody who is
    signed out already just gets the sign-in page (SIGN-32).

    A page of the Django admin goes to the admin's own sign-in page, the only one that
    takes the developer's password (SIGN-34).

    An ask from inside a page (htmx) sends the whole page to sign in, never just a part of
    it, and back to that page after it, not to the part it asked for (SIGN-29).

    A file to save opens no page: after it the sign-in page would still stand there, as if the
    code had failed. So it leads back to the page whose Download was tapped.
    """
    # Of the person whose session ended here.
    forget_notices(request)
    if request.resolver_match.view_name == "users:sign_out":
        return whole_page_to(request, reverse("users:sign_in"))
    if request.method == "POST":
        messages.warning(
            request,
            _("You were signed out, so your last change was not saved. Sign in, then do it again."),
        )
    login_url = reverse("admin:login") if in_the_admin(request) else None
    back_to = request.get_full_path()
    if request.headers.get("HX-Request") == "true":
        back_to = page_behind(request, "HX-Current-URL")
    elif is_download(request):
        back_to = page_behind(request, "Referer")
    return whole_page_to(request, redirect_to_login(back_to, login_url).url)


def page_behind(request, header):
    """The page that this was asked from, as this header names it: a path of this site. The start
    page when it is not one."""
    page = request.headers.get(header, "")
    parts = urlsplit(page if on_this_site(request, page) else "")
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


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

    The one exception is a view marked @kept_by_the_browser: an item's photo. "private"
    keeps it out of any cache but the person's own browser. What such a view refuses is
    never kept.

    It stands above SessionMiddleware, which tells the browser that every answer depends on
    its cookies ("Vary: Cookie"). A photo does not, and one new cookie, like the one of the
    first form, would make the browser ask for every photo again. Nor does a kept answer hold a
    cookie: the person's session would lie in the browser's cache with it. The answer comes back
    through here last, when AuthenticationMiddleware has long set request.user.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # A request refused before anyone asked who sent it has no user.
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            if response.status_code == 200 and may_be_kept(request):
                patch_cache_control(response, private=True, max_age=A_YEAR, immutable=True)
                del response["Vary"]
                response.cookies.clear()
            else:
                add_never_cache_headers(response)
        return response


def may_be_kept(request):
    # None for an address that no page has.
    match = request.resolver_match
    return match is not None and getattr(match.func, "kept_by_the_browser", False)
