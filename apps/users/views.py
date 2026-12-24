"""The pages of users: signing in and out, the Users screen and Business details.
Thin: from the request to a form, a service and the answer (docs/ARCHITECTURE.md).

Signing in is one page with one box (SIGN-36). A code of 8 letters signs the device in there and
then. An email goes on to the page for the 6 digits. Each step has its own address, and a form
that went through answers with a redirect, so Back or a refresh never sends it again.
"""

import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.formats import time_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from apps.core.forms import point_at_the_problem, refuse
from apps.core.htmx import asks_for_a_part, render_box, whole_page_to
from apps.core.text import tidy
from apps.users import services
from apps.users.addresses import count_try, tries_end_at
from apps.users.decorators import page
from apps.users.forms import (
    BusinessDetailsForm,
    EditUserForm,
    EmailCodeForm,
    NewUserForm,
    WhoForm,
)
from apps.users.selectors import (
    CODE_DAY,
    CODE_GAP,
    CODE_HOUR,
    CODE_TIME,
    CODES_PER_DAY,
    CODES_PER_HOUR,
    WRONG_CODE_TIME,
    WRONG_CODES,
    WRONG_CODES_ON_A_BROWSER,
    details_of,
    email_code_tries_left,
    logo_bytes,
    next_page,
    people_of,
    plain_code,
    shown_code,
    shown_until,
    signs_in_by_email,
    wait_ends_at,
)

# The start page, by its address name: it is in an app above this one (docs/SCREENS.md).
START = "home:home"

# What the browser's session keeps while a person signs in, all gone once they are in. PENDING
# holds what they typed ("who", only ever an email) and the page they first asked for ("next"). On
# the step of the 6 digits it also holds "step", the code's key ("code"), when it was asked for,
# and the wrong tries.
PENDING = "sign_in"
# When this browser asked for a code by email, in the last day (SIGN-10).
ASKED = "sign_in_codes_asked"
# When this browser typed a wrong code of 8 letters, in the last 15 minutes (SIGN-21).
WRONG = "sign_in_wrong_codes"


# ---------------------------------------------------------------------------
# Signing in


# Public: nobody is signed in yet.
@login_not_required
@never_cache
# The box may hold a code, which never reaches an error report.
@sensitive_post_parameters("who")
@require_http_methods(["GET", "POST"])
def sign_in(request):
    """The one box, for every role (SIGN-1, SIGN-36)."""
    if request.user.is_authenticated:
        return redirect(START)  # SIGN-26
    pending = request.session.get(PENDING, {})
    if request.method == "POST":
        form = WhoForm(request.POST)
        next_address = next_page(request, request.POST.get("next", ""))
        if form.is_valid():
            step = _with_email if form.is_email() else _with_letter_code
            answer = step(request, form, next_address)
            if answer is not None:
                return answer
    else:
        # A code of 8 letters is never kept, so only an email comes back here.
        form = WhoForm(initial={"who": pending.get("who", "")})
        next_address = (
            next_page(request, request.GET["next"])
            if "next" in request.GET
            else pending.get("next", "")
        )
    context = {"form": form, "next": next_address, "key": uuid.uuid7()}
    return render(request, "users/sign_in.html", context, status=422 if form.errors else 200)


# Public: a step of signing in, so nobody is signed in yet.
@login_not_required
@never_cache
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def sign_in_code(request):
    """The 6 digits from an Owner's email. Every email that comes here gets this same page and
    the same answers, so it never tells who is an Owner (SIGN-4, SIGN-11).

    The code in the database only decides who gets in. What the page says comes from this
    browser's session, for every email alike: a code that ended early, because another browser
    asked for a newer one, would otherwise tell that there was a code."""
    if request.user.is_authenticated:
        return redirect(START)
    pending = request.session.get(PENDING, {})
    if pending.get("step") != "code":
        return redirect("users:sign_in")  # SIGN-13
    form = EmailCodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        code = form.cleaned_data["code"]
        if pending["code"]:
            owner = authenticate(request, sign_in_code_id=pending["code"], email_code_secret=code)
            if owner is not None:
                return _signed_in(request, owner, pending["next"])
        pending["wrong"] += 1
        request.session[PENDING] = pending
        left = _tries_left_here(pending)
        if not left:
            # Too old, or 5 wrong tries: back to the one box, with the email kept.
            request.session[PENDING] = {"who": pending["who"], "next": pending["next"]}
            messages.error(
                request, _("That code no longer works. Press Continue to get a new one.")
            )
            return redirect("users:sign_in")
        form.add_error(
            "code",
            ngettext("Wrong code. %(left)d try left.", "Wrong code. %(left)d tries left.", left)
            % {"left": left},
        )
    context = {"form": form, "email": pending["who"]}
    return render(request, "users/sign_in_code.html", context, status=422 if form.errors else 200)


def _with_email(request, form, next_address):
    """Sends a code, and goes on to the page for the 6 digits, with the same answer for any email
    (SIGN-4). None when the box shows again, because this browser asked too often (SIGN-10)."""
    email = form.cleaned_data["who"]
    pending = request.session.get(PENDING, {})
    asked_before = pending.get("step") == "code" and pending["who"].lower() == email.lower()
    wait = _ask_wait(request)
    if wait and asked_before:
        # The code this browser waits for still works.
        messages.warning(request, wait)
        return redirect("users:sign_in_code")
    if wait:
        # Said at the box, and kept nowhere: a stranger who keeps no cookie would leave a session
        # with each send, also while their address waits (SIGN-41).
        form.add_error("who", wait)
        return None
    try:
        record = services.send_sign_in_code(email, _form_key(request))
    except services.CodeNotSent:
        # Nothing was changed, so the code of an earlier email still works (SIGN-12).
        if asked_before and email_code_tries_left(pending["code"]):
            messages.error(
                request,
                _("The new email did not go out. The code from the email before it still works."),
            )
            return redirect("users:sign_in_code")
        # Back to the one box, where a code by phone is typed too (SIGN-14). This try counts
        # towards no limit (SIGN-12).
        request.session[PENDING] = {"who": email, "next": next_address}
        messages.error(
            request,
            _(
                "The email did not go out, so there is no code. Try again in a minute. If it "
                "keeps happening, call the developer for a code by phone."
            ),
        )
        return redirect("users:sign_in")
    _keep_times(request, ASKED, [*_times(request, ASKED, CODE_DAY), timezone.now()])
    count_try(request)
    request.session[PENDING] = {
        "who": email,
        "next": next_address,
        "step": "code",
        "code": str(record.pk) if record else None,
        "asked_at": timezone.now().isoformat(),
        "wrong": 0,
    }
    return redirect("users:sign_in_code")


def _form_key(request):
    """The key the sign-in page made for its form, or a new one when it sent none."""
    try:
        key = uuid.UUID(request.POST.get("key", ""))
    except ValueError:
        return uuid.uuid7()
    # Only a UUID7 may become a key (ADR-0008).
    return key if key.version == 7 else uuid.uuid7()


def _tries_left_here(pending):
    """The tries this browser has left for the code it asked for, and none after the 10 minutes
    a code lasts, whether or not a code went out (SIGN-11)."""
    if timezone.now() - parse_datetime(pending["asked_at"]) >= CODE_TIME:
        return 0
    return max(0, WRONG_CODES - pending["wrong"])


@sensitive_variables()
def _with_letter_code(request, form, next_address):
    """A code of 8 letters, from an Owner or by phone, signs this device in. None when the box
    shows again, with one answer whatever the reason (SIGN-20)."""
    typed = form.cleaned_data["who"]
    wait = _code_wait(request)
    if wait is None:
        person = authenticate(request, letter_code_secret=typed)
        if person is not None:
            return _signed_in(request, person, next_address)
        # What cannot be a code at all is a slip, not a guess, so it counts nothing.
        if plain_code(typed) is not None:
            wrong = _times(request, WRONG, WRONG_CODE_TIME)
            _keep_times(request, WRONG, [*wrong, timezone.now()])
            count_try(request)
        # The fifth wrong code starts the wait. It is said at once, so nobody asks an Owner for
        # a new code that would end before the wait does.
        wait = _code_wait(request)
    if wait:
        form.add_error("who", wait)
    else:
        form.add_error(
            "who", _("That code does not work. Check the letters, or ask the Owner for a new one.")
        )
    return None


def _signed_in(request, user, next_address):
    """Signs this device in, then opens the page first asked for, or the start page (SIGN-27)."""
    for key in (PENDING, ASKED, WRONG):
        request.session.pop(key, None)
    login(request, user)
    # A code sent to the wrong person shows here at once.
    messages.success(request, _("You are signed in as %(name)s.") % {"name": user.shown_name()})
    return redirect(next_address or START)


def _ask_wait(request):
    """What to say while this browser, or its internet address, may not ask for a code by email;
    None when it may (SIGN-10, SIGN-21). It counts every email alike, so it never tells who has an
    email here."""
    asked = _times(request, ASKED, CODE_DAY)
    waits = [
        wait_ends_at(asked, 1, CODE_GAP),
        wait_ends_at(asked, CODES_PER_HOUR, CODE_HOUR),
        wait_ends_at(asked, CODES_PER_DAY, CODE_DAY),
    ]
    ends = max(filter(None, waits), default=None)
    if ends is None:
        return _address_wait(request)
    return _(
        "A code was asked for on this device a short time ago. You can ask for another after "
        "%(time)s."
    ) % {"time": _end_of_wait(ends)}


def _code_wait(request):
    """What to say while this browser, or its internet address, may not try a code of 8 letters;
    None when it may (SIGN-21)."""
    wrong = _times(request, WRONG, WRONG_CODE_TIME)
    ends = wait_ends_at(wrong, WRONG_CODES_ON_A_BROWSER, WRONG_CODE_TIME)
    if ends is None:
        return _address_wait(request)
    return _("Too many wrong codes on this device. Try again after %(time)s.") % {
        "time": _end_of_wait(ends)
    }


def _address_wait(request):
    """What to say while nobody may try from this internet address; None when they may (SIGN-21)."""
    ends = tries_end_at(request)
    if ends is None:
        return None
    return _(
        "Too many tries to sign in from this internet connection. Try again after %(time)s."
    ) % {"time": _end_of_wait(ends)}


def _end_of_wait(ends):
    """The time a wait ends, as a page says it. It is never more than a day away."""
    until = shown_until(ends)
    time = time_format(until)
    is_today = until.date() == timezone.localdate()
    return time if is_today else _("%(time)s tomorrow") % {"time": time}


def _times(request, key, within):
    """The times this browser's session keeps under this key, from the last `within`."""
    times = [parse_datetime(value) for value in request.session.get(key, [])]
    return [time for time in times if timezone.now() - time < within]


def _keep_times(request, key, times):
    request.session[key] = [time.isoformat() for time in times]


# ---------------------------------------------------------------------------
# Signing out


@page(every_member=True)
@require_http_methods(["GET", "POST"])
def sign_out(request):
    """Asks first (SIGN-30). Only the card's own button, a POST, signs out (SIGN-31)."""
    if request.method == "POST":
        services.forget_notices(request)
        logout(request)
        return redirect(settings.LOGIN_URL)  # SIGN-32
    return render(request, "users/sign_out.html")


# ---------------------------------------------------------------------------
# The Users screen. The list and a person's box ask for make_sign_in_code, and what changes a
# person asks for manage_users, so ROLE-41 can move to another role with one line.


@page("users.make_sign_in_code")
@require_safe
def users(request):
    """Everyone who signs in, and when each was last here (SIGN-39)."""
    people = people_of(request.business)
    context = {
        "turned_on": [person for person in people if person.is_active],
        "turned_off": [person for person in people if not person.is_active],
        "new_key": uuid.uuid7(),
    }
    return render(request, "users/users.html", context)


@page("users.make_sign_in_code")
@require_safe
def user_box(request, key):
    return _user_box(request, _person(request, key))


@page("users.manage_users")
@require_http_methods(["GET", "POST"])
def new_user(request, key):
    """Adds a person, then opens their own page, where the Owner makes their first code."""
    form = NewUserForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            person, added_now = services.add_user(
                request.business, request.branch, key, by=request.user, **form.cleaned_data
            )
        except ValidationError as refused:
            refuse(form, refused)
        else:
            name = person.user.shown_name()
            if added_now or _same_person(person, form.cleaned_data):
                messages.success(request, _("%(name)s is added.") % {"name": name})
                return whole_page_to(request, _address_of(person))
            # Like a form brought back by Back, and filled in for the next person.
            messages.warning(
                request,
                _(
                    "Nothing new was saved: this form already added %(name)s. Press Add a user "
                    "for the next person."
                )
                % {"name": name},
            )
            return whole_page_to(request, _list_address())
    point_at_the_problem(form)
    context = {"form": form, "key": key}
    status = 422 if form.errors else 200
    return render_box(request, "users/new_user_box.html", context, status)


@page("users.manage_users")
@require_http_methods(["GET", "POST"])
def edit_user(request, key):
    """Changes a person's name, or their role (SIGN-40)."""
    person = _person(request, key)
    # A person whose session ended while they saved comes back here with a GET.
    if request.method == "GET":
        return whole_page_to(request, _list_address())
    form = EditUserForm(request.POST, role=person.role)
    if form.is_valid():
        try:
            person = services.edit_user(request.business, key, by=request.user, **form.changes())
        except ValidationError as refused:
            refuse(form, refused)
        else:
            messages.success(
                request,
                _("Saved: %(name)s, %(role)s.")
                % {"name": person.user.shown_name(), "role": person.get_role_display()},
            )
            return whole_page_to(request, _list_address())
    point_at_the_problem(form)
    return _user_box(request, person, form, status=422)


@page("users.make_sign_in_code")
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def make_code(request, key, new_key):
    """A code for one person, in this answer only: never in a redirect, or in a page that can
    show it again (SIGN-15, SIGN-18)."""
    person = _person(request, key)
    if request.method == "GET":
        return whole_page_to(request, _list_address())
    try:
        made = services.make_sign_in_code(request.business, key, new_key, by=request.user)
    except ValidationError as refused:
        # Turned off since the box was opened.
        messages.error(request, " ".join(refused.messages))
        return whole_page_to(request, _list_address())
    if made is None:
        messages.warning(
            request,
            _(
                "A code for %(name)s was made a moment ago, and is not shown again. If you did "
                "not see it, make a new one."
            )
            % {"name": person.user.shown_name()},
        )
        return whole_page_to(request, _address_of(person))
    code, record = made
    context = {
        "person": person,
        "code": shown_code(code),
        "ends_at": record.ends_at,
        "sign_in_address": request.build_absolute_uri(settings.LOGIN_URL),
    }
    return render_box(request, "users/code_box.html", context)


@page("users.manage_users")
@require_http_methods(["GET", "POST"])
def turn_off(request, key):
    """Asks first, because every device of the person then needs a new code (SIGN-33)."""
    person = _person(request, key)
    if request.method == "GET":
        return render_box(request, "users/turn_off_box.html", {"person": person})
    try:
        services.turn_off(request.business, key, by=request.user)
    except ValidationError as refused:
        messages.error(request, " ".join(refused.messages))
    else:
        messages.success(request, _("%(name)s is turned off.") % {"name": person.user.shown_name()})
    return whole_page_to(request, _list_address())


@page("users.manage_users")
@require_http_methods(["GET", "POST"])
def turn_on(request, key):
    """Lets a person in again, with a new code (SIGN-38)."""
    person = _person(request, key)
    if request.method == "GET":
        return whole_page_to(request, _list_address())
    services.turn_on(request.business, key, by=request.user)
    messages.success(request, _("%(name)s is turned on.") % {"name": person.user.shown_name()})
    return whole_page_to(request, _address_of(person))


def _person(request, key):
    """The membership with this key in this business; "not found" for any other."""
    return get_object_or_404(people_of(request.business), pk=key)


def _user_box(request, person, form=None, status=200):
    if form is None:
        opened_with = {"name": person.user.shown_name(), "role": person.role}
        form = EditUserForm(initial=opened_with, role=person.role)
    context = {
        "person": person,
        "form": form,
        "by_email": signs_in_by_email(person.role),
        "is_me": person.user_id == request.user.pk,
        "new_key": uuid.uuid7(),
    }
    return render_box(request, "users/user_box.html", context, status)


def _same_person(person, typed):
    """Whether this form was sent twice, and not filled in again for someone else."""
    email = typed["email"] if signs_in_by_email(typed["role"]) else ""
    return (person.user.shown_name(), person.role, person.user.email.lower()) == (
        tidy(typed["name"]),
        typed["role"],
        email.lower(),
    )


def _list_address():
    return reverse("users:users")


def _address_of(person):
    return reverse("users:user", args=[person.pk])


# ---------------------------------------------------------------------------
# Business details: what every paper prints at its top and foot

DETAILS_PAGE = "users/business_details.html"


@page("users.edit_business_details")
@require_http_methods(["GET", "POST"])
def business_details(request):
    """The details, in one form (PAPER-16). Refused, only the form comes back when htmx asks."""
    details = details_of(request.business)
    if request.method == "GET":
        form = BusinessDetailsForm(details=details)
        return render(request, DETAILS_PAGE, {"details": details, "form": form})
    form = BusinessDetailsForm(request.POST, request.FILES, details=details)
    if form.is_valid():
        changes = form.changes()
        try:
            services.save_business_details(request.business, request.user, changes=changes)
        except ValidationError as refused:
            refuse(form, refused)
        else:
            if changes:
                messages.success(request, _("Saved. New papers print these details."))
            else:
                messages.info(request, _("Nothing changed, so nothing was saved."))
            return whole_page_to(request, reverse("users:business_details"))
    form.ask_again_for_the_logo()
    point_at_the_problem(form)
    part = "#details_form" if asks_for_a_part(request) else ""
    context = {"details": details, "form": form}
    return render(request, f"{DETAILS_PAGE}{part}", context, status=422)


@page(every_member=True)
@require_safe
def logo(request, key):
    """The logo of one save of the details. It stands on every paper, so no role is kept from it."""
    return HttpResponse(logo_bytes(request.business, key), content_type="image/png")
