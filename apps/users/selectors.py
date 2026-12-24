"""Reads for users: rules that read data, never change it (docs/ARCHITECTURE.md)."""

import posixpath
from datetime import timedelta
from urllib.parse import unquote, urlsplit

from django.db.models import Count, Max, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from apps.users.models import BusinessDetails, CodeKind, Membership, SignInCode, User
from apps.users.roles import permissions_of

#: The lockout for the developer's password (SIGN-35).
LOCK_AFTER = 5
LOCK_TIME = timedelta(minutes=15)

#: Every code works for 10 minutes (SIGN-5, SIGN-17).
CODE_TIME = timedelta(minutes=10)

#: An Owner's code by email: 5 tries (SIGN-11), one a minute, 3 an hour and 10 a day (SIGN-9).
WRONG_CODES = 5
CODE_GAP = timedelta(minutes=1)
CODE_HOUR = timedelta(hours=1)
CODES_PER_HOUR = 3
CODE_DAY = timedelta(days=1)
CODES_PER_DAY = 10

#: A browser that types 5 wrong codes of 8 letters in 15 minutes waits (SIGN-21).
WRONG_CODES_ON_A_BROWSER = 5
WRONG_CODE_TIME = timedelta(minutes=15)

#: The longest address kept while a person signs in. It waits in the session, which anyone may
#: start, so nobody fills the database with it.
NEXT_MAX_LENGTH = 500

#: A code from an Owner, or by phone: 8 letters from 20, with no vowels and nothing that
#: looks like a digit, as RFC 8628 gives it (SIGN-14, SIGN-16).
CODE_LETTERS = "BCDFGHJKLMNPQRSTVWXZ"
CODE_LENGTH = 8


# ---------------------------------------------------------------------------
# People, and what they may do


def membership_of(user):
    """This user's place in the business, with the business and its branch, in one query.

    None for a visitor, for a person who is turned off (SIGN-33), and for the developer,
    whatever the data says (SIGN-34).

    The answer stays on the user object, and each request loads its user again, so a
    page asks the database once however often it checks a permission, and a changed role
    counts from the next request.
    """
    if not user.is_active or user.is_developer:
        return None
    if not hasattr(user, "_membership"):
        user._membership = (
            # not for_business: this is how a request finds its business and its branch.
            Membership.objects.filter(user=user, is_active=True)
            .select_related("business", "branch")
            .first()
        )
    return user._membership


def people_of(business):
    """Everyone who signs in to this business, the turned-off ones last, each group by
    name (SIGN-39). A person's last_here_at is empty until they first sign in."""
    return (
        # not for_branch: the Owner sees every person of the business.
        Membership.objects.for_business(business)
        .select_related("user")
        .order_by("-is_active", Lower("user__first_name"), "id")
    )


def signs_in_by_email(role):
    """Whether this role signs in with an email and a code sent to it, like an Owner, and
    not with a code from an Owner (SIGN-2). Asked of the permission list, so a role added
    later starts with a code from an Owner (ROLE-5)."""
    return "users.sign_in_by_email" in permissions_of(role)


def may_open(user, view):
    """Whether this user may open this page: the one check, asked by every page and every
    menu row (ROLE-6, ROLE-8).

    Only a member gets in, so a superuser's yes to every permission opens nothing. A page
    with no mark is refused to everyone.
    """
    mark = getattr(view, "page_mark", None)
    if mark is None or membership_of(user) is None:
        return False
    return mark.every_member or user.has_perm(mark.permission)


# ---------------------------------------------------------------------------
# What the papers print about the business


def details_of(business, *, at=None):
    """The business's details as they were last saved (PAPER-16), or as they were `at` a moment, for
    a paper that was made then (PAPER-3). Until then, a row that is not saved, with only the
    business's name (PAPER-17)."""
    rows = BusinessDetails.objects.for_business(business)
    if at is not None:
        rows = rows.filter(made_at__lte=at)
    saved = rows.select_related("made_by").order_by("-made_at", "-pk").first()
    return saved or BusinessDetails(business=business, name=business.name)


def letterhead_files(details):
    """The files that the top of a paper names, for its PDF (apps/core/pdf.py): the logo of these
    details, from the database, under the address that templates/components/letterhead.html
    writes."""
    if not details.logo:
        return {}
    return {reverse("users:logo", args=[details.pk]): (bytes(details.logo), "image/png")}


def logo_bytes(business, key):
    """The logo that one save of the details holds, as a PNG; or not found."""
    with_a_logo = BusinessDetails.objects.for_business(business).exclude(logo=b"")
    return bytes(get_object_or_404(with_a_logo.only("logo"), pk=key).logo)


# ---------------------------------------------------------------------------
# The developer's password


def user_by_username(username):
    """The user with this username, whatever its capitals; or None."""
    return User.objects.filter(username__iexact=username.strip()).first()


def is_locked(user):
    """Whether five wrong passwords in a row lock this user now, for 15 minutes from the
    last one (SIGN-35)."""
    return (
        user.wrong_passwords >= LOCK_AFTER
        and user.last_wrong_password_at is not None
        and timezone.now() - user.last_wrong_password_at < LOCK_TIME
    )


# ---------------------------------------------------------------------------
# Sign-in codes


def owner_by_email(email):
    """The person who signs in with this email, whatever its capitals (SIGN-3); or None,
    also when they are turned off (SIGN-4)."""
    user = User.objects.filter(email__iexact=email.strip()).exclude(email="").first()
    membership = membership_of(user) if user is not None else None
    return user if membership is not None and signs_in_by_email(membership.role) else None


def may_ask_for_code(owner):
    """Whether this Owner may get a new code by email now: one a minute, 3 an hour and 10 a day
    (SIGN-9).

    Counted from the codes in the database, so clearing a browser's cookies never starts
    the count again.
    """
    now = timezone.now()
    asked = SignInCode.objects.filter(
        user=owner, kind=CodeKind.EMAIL, created_at__gt=now - CODE_DAY
    ).aggregate(
        in_a_day=Count("id"),
        in_an_hour=Count("id", filter=Q(created_at__gt=now - CODE_HOUR)),
        newest=Max("created_at"),
    )
    if asked["newest"] is not None and now - asked["newest"] < CODE_GAP:
        return False
    return asked["in_an_hour"] < CODES_PER_HOUR and asked["in_a_day"] < CODES_PER_DAY


def tries_left(sign_in_code):
    """How many more tries a code by email has (SIGN-11). None are left once it is used
    or ended, and a missing code (None) has none either."""
    if sign_in_code is None or sign_in_code.used_at is not None:
        return 0
    if sign_in_code.ends_at <= timezone.now():
        return 0
    return max(0, WRONG_CODES - sign_in_code.wrong_tries)


def email_code_tries_left(sign_in_code_id):
    """tries_left() for the code by email that a browser waits for, found by its key."""
    return tries_left(SignInCode.objects.filter(pk=sign_in_code_id, kind=CodeKind.EMAIL).first())


def plain_code(typed):
    """The 8 letters of a code from an Owner or by phone, however they were typed: capitals,
    spaces and dashes never matter (SIGN-16). None when it cannot be one."""
    code = "".join(letter for letter in typed.upper() if letter.isalnum())
    if len(code) != CODE_LENGTH or not set(code) <= set(CODE_LETTERS):
        return None
    return code


def shown_code(code):
    """A code of 8 letters as it is shown: two groups of 4, like BCDF-GHJK (SIGN-16)."""
    half = CODE_LENGTH // 2
    return f"{code[:half]}-{code[half:]}"


# ---------------------------------------------------------------------------
# The sign-in pages


def on_this_site(request, address):
    """Whether this address is on this site, so going there never sends a person to another
    one (SIGN-27, SIGN-29)."""
    return url_has_allowed_host_and_scheme(
        address, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )


def next_page(request, asked):
    """The page a person first asked for, to open after signing in: a path of this site, short
    enough to keep. Empty for anything else, which then opens the start page (SIGN-27).

    Never the Sign out page, which Back asks for after signing out: nobody signs in to be
    asked whether to sign out."""
    if not asked.startswith("/") or len(asked) > NEXT_MAX_LENGTH:
        return ""
    if not on_this_site(request, asked) or _path_of(asked) == _path_of(reverse("users:sign_out")):
        return ""
    return asked


def _path_of(address):
    """Where a browser and this site end up with this address, with no slash at its end. So
    /users/../sign-out and /%73ign-out/ are the Sign out page too."""
    # A browser reads a backslash as a slash.
    return posixpath.normpath(unquote(urlsplit(address.replace("\\", "/")).path))


def wait_ends_at(times, limit, within):
    """When a wait ends: the moment fewer than `limit` of these times are left in the last
    `within`. None when fewer are already (SIGN-10, SIGN-21)."""
    now = timezone.now()
    recent = sorted(time for time in times if now - time < within)
    if len(recent) < limit:
        return None
    # The oldest ones leave first. When this one leaves, fewer than the limit are left.
    return recent[-limit] + within


def shown_until(moment):
    """When a wait ends, as a page says it: in India time, rounded up to the next whole minute,
    so trying again after that time always works."""
    local = timezone.localtime(moment)
    if local.second or local.microsecond:
        local = local.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return local
