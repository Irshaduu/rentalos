"""Changes to users: rules that change data (docs/ARCHITECTURE.md).

The rules: docs/rules/sign-in.md, docs/rules/roles.md and docs/rules/papers.md.
"""

import io
import logging
import secrets
import uuid
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext_lazy as _
from django.views.decorators.debug import sensitive_variables
from PIL import Image

from apps.businesses.models import Branch, Business, Godown
from apps.businesses.services import save_once
from apps.core.text import tidy, tidy_lines
from apps.users.models import (
    LETTER_KINDS,
    BusinessDetails,
    CodeKind,
    Membership,
    Role,
    SignInCode,
    User,
)
from apps.users.selectors import (
    CODE_LENGTH,
    CODE_LETTERS,
    CODE_TIME,
    LOCK_TIME,
    WRONG_CODES,
    details_of,
    is_locked,
    may_ask_for_code,
    membership_of,
    owner_by_email,
    people_of,
    plain_code,
    signs_in_by_email,
    tries_left,
)

logger = logging.getLogger(__name__)

#: How often a visit is written down while a person works (SIGN-39).
VISIT_GAP = timedelta(minutes=5)

#: What save_business_details() may change.
DETAILS = [
    "name",
    "address",
    "phone",
    "second_phone",
    "logo",
    "how_to_pay",
    "estimate_note",
    "bill_note",
]

#: The most pixels a logo keeps, across and down (PAPER-18). That is sharp on any printer, at the
#: size a paper prints it.
LOGO_SIZE = (800, 400)


# ---------------------------------------------------------------------------
# A business and its people


@transaction.atomic
def set_up_business(*, name, branch_name, godown_name, owner_name, owner_email, key=None):
    """A new business with its first branch, its godown and its first Owner (ADR-0020).

    Everything is saved together, or nothing is. Answers with the business. `key` is for the
    made-up business, which is found again by it. Every other one gets a new key.
    """
    business = Business(id=key or uuid.uuid7(), name=tidy(name))
    branch = Branch(business=business, name=tidy(branch_name))
    godown = Godown(business=business, branch=branch, name=tidy(godown_name))
    for record in (business, branch, godown):
        record.full_clean()
        record.save()
    # by=None: a business with nobody in it yet, set up by the developer.
    first = {"name": owner_name, "role": Role.OWNER, "email": owner_email}
    add_user(business, branch, uuid.uuid7(), by=None, **first)
    return business


@transaction.atomic
def add_user(business, branch, key, *, by, name, role, email=""):
    """Adds a person with their role, under the key their form was opened with (SIGN-37).

    Answers with the membership and whether this call saved it: the same form sent twice
    adds one person (save_once()). An email is kept only for a role that signs in with
    one, and there it is needed (SIGN-3). `by` is the user who adds them, and None only for
    the first person of a new business.
    """
    # One change of a business's people at a time, so a second send finds the first.
    _lock_business(business)
    if by is not None:
        _refuse_if_turned_off(business, by)
    saved = people_of(business).filter(pk=key).first()
    if saved is not None:
        return saved, False
    # Their key is their username: nobody types it, and Django needs one (SIGN-2).
    user = User(first_name=_person_name(name))
    user.username = user.pk.hex
    if signs_in_by_email(role):
        user.email = User.objects.normalize_email(email.strip())
        if not user.email:
            raise ValidationError({"email": _("An Owner needs an email: it is how they sign in.")})
    user.set_unusable_password()
    user.full_clean()
    user.save()
    return save_once(Membership(id=key, business=business, branch=branch, user=user, role=role))


@transaction.atomic
def edit_user(business, key, *, by, name=None, role=None):
    """Changes a person's name, and their role when neither the old nor the new one signs
    in by email (SIGN-40). The new role counts from their next page.

    `by` is the user who does it. Only what they changed is given, and None stays as it is
    in the database, so two Owners never undo each other's work.
    """
    _lock_business(business)
    _refuse_if_turned_off(business, by)
    membership = get_object_or_404(people_of(business), pk=key)
    if name is not None:
        user = membership.user
        user.first_name = _person_name(name)
        user.full_clean()
        user.save(update_fields=["first_name"])
    if role is not None and role != membership.role:
        if signs_in_by_email(role) or signs_in_by_email(membership.role):
            raise ValidationError(
                {"role": _("An Owner signs in another way. Add them as a new user instead.")}
            )
        membership.role = role
        membership.full_clean()
        membership.save(update_fields=["role"])
    return membership


@transaction.atomic
def turn_off(business, key, *, by):
    """Stops a person's use of the system: every device is signed out, and no code works
    (SIGN-33). Their past work stays. Turning off twice changes nothing.

    `by` is the user who does it. Nobody turns themselves off, and two Owners who turn
    each other off at one moment meet at the lock: the second is refused, because the
    first already turned them off. So someone who can let people in always stays (SIGN-38).
    """
    _lock_business(business)
    membership = get_object_or_404(people_of(business), pk=key)
    if membership.user_id == by.pk:
        raise ValidationError(_("You cannot turn yourself off."))
    _refuse_if_turned_off(business, by)
    if not membership.is_active:
        return membership
    membership.is_active = False
    membership.save(update_fields=["is_active"])
    # Each session holds a hash made from this field, so a new value ends them all for
    # good. Without it, a device not used while the person was off would come alive again
    # when they are turned back on.
    membership.user.set_unusable_password()
    membership.user.save(update_fields=["password"])
    # Also the codes they made for others: one of those would let them in as that person.
    _end_open_codes(SignInCode.objects.filter(Q(user=membership.user) | Q(made_by=membership.user)))
    return membership


@transaction.atomic
def turn_on(business, key, *, by):
    """Lets a person who was turned off use the system again. Every device of theirs
    then needs a new code (SIGN-38). `by` is the user who does it, never someone who was
    just turned off: they would let themselves in again."""
    _lock_business(business)
    _refuse_if_turned_off(business, by)
    membership = get_object_or_404(people_of(business), pk=key)
    membership.is_active = True
    membership.save(update_fields=["is_active"])
    return membership


def note_visit(membership):
    """Keeps when this person was last here (SIGN-39). Written at most once in 5 minutes,
    so it costs most pages nothing."""
    now = timezone.now()
    if membership.last_here_at is None or now - membership.last_here_at >= VISIT_GAP:
        membership.last_here_at = now
        membership.save(update_fields=["last_here_at"])


def forget_notices(request):
    """Drops every notice that was not shown yet. The browser keeps them, so the next person at
    the sign-in page would read them (SIGN-32). And what an earlier answer said when it never came,
    on a weak signal, would read as if it were about the form that was sent again."""
    storage = messages.get_messages(request)
    # Reading them drops them for the next page.
    list(storage)
    # Django keeps what was read for the rest of this request, so this page would still show it.
    storage._loaded_data = []


def _lock_business(business):
    """Two changes of one business's people, or of its details, at the same moment run one after
    the other."""
    Business.objects.select_for_update(no_key=True).get(pk=business.pk)


def _refuse_if_turned_off(business, by):
    """Refuses a change by someone who was turned off a moment ago, after their page opened.
    Asked after _lock_business(), so the answer stays true until the change is saved."""
    if not people_of(business).filter(user=by, is_active=True).exists():
        raise PermissionDenied


def _person_name(typed):
    name = tidy(typed)
    if not name:
        raise ValidationError({"name": _("Type the person's name.")})
    return name


# ---------------------------------------------------------------------------
# What the papers print about the business


@transaction.atomic
def save_business_details(business, by, *, changes, now=None):
    """Keeps the business's details with these changes, as a new row (PAPER-16).

    `changes` holds only the boxes this person changed, so two Owners never undo each other's
    work. A new logo is a picture as read_picture() gives it (apps/core/pictures.py), and None
    takes the logo away. What is the same as the last save adds no row, like a form sent twice.
    Answers with the row that counts now.
    """
    if unknown := changes.keys() - set(DETAILS):
        raise ValueError(f"The details have no {', '.join(sorted(unknown))}.")
    changes = {name: _kept_detail(name, value) for name, value in changes.items()}
    _lock_business(business)
    _refuse_if_turned_off(business, by)
    last = details_of(business)
    kept = {name: getattr(last, name) for name in DETAILS}
    now = now or timezone.now()
    new = BusinessDetails(business=business, made_by=by, made_at=now, **kept | changes)
    # It also puts a phone number in its kept form.
    new.full_clean()
    if all(getattr(new, name) == kept[name] for name in DETAILS):
        return last
    new.save()
    return new


def _kept_detail(name, value):
    """What a changed box is kept as."""
    if name == "logo":
        return logo_from(value) if value else b""
    return tidy_lines(value) if name == "address" else tidy(value)


def logo_from(picture):
    """The logo made from a picture, as a PNG (PAPER-18): it keeps a logo's sharp edges and its
    clear parts. Nothing else of its file is in it."""
    logo = picture.copy()
    logo.thumbnail(LOGO_SIZE, Image.Resampling.LANCZOS)
    # Pillow would write the file's own notes again.
    logo.info = {}
    file = io.BytesIO()
    logo.save(file, "PNG", optimize=True)
    return file.getvalue()


# ---------------------------------------------------------------------------
# The developer's password


@transaction.atomic
def count_wrong_password(user):
    """Counts one more wrong password in a row (SIGN-35).

    The user's row is locked first, so two wrong tries at the same moment count as two.
    One that comes 15 minutes or more after the one before starts the count again. While
    the user is locked nothing is counted, so the lock never grows longer.
    """
    user = User.objects.select_for_update(no_key=True).get(pk=user.pk)
    if is_locked(user):
        return
    now = timezone.now()
    last = user.last_wrong_password_at
    in_a_row = last is not None and now - last < LOCK_TIME
    user.wrong_passwords = user.wrong_passwords + 1 if in_a_row else 1
    user.last_wrong_password_at = now
    user.save(update_fields=["wrong_passwords", "last_wrong_password_at"])


@transaction.atomic
def clear_wrong_passwords(user):
    """The right password clears the count (SIGN-35). With no count, nothing is written.

    Answers whether they may come in. The lock is asked again on the locked row, because
    checking a password is slow: wrong ones sent at the same moment may have locked the
    user meanwhile, and then the right one is refused too.
    """
    user = User.objects.select_for_update(no_key=True).get(pk=user.pk)
    if is_locked(user):
        return False
    if user.wrong_passwords:
        user.wrong_passwords, user.last_wrong_password_at = 0, None
        user.save(update_fields=["wrong_passwords", "last_wrong_password_at"])
    return True


# ---------------------------------------------------------------------------
# Sign-in codes. Every function that holds a plain code hides it from error reports.


class CodeNotSent(Exception):
    """The email with a sign-in code did not go out (SIGN-12)."""


@sensitive_variables()
def code_hash(code):
    """A code as it is kept: only a hash, made with the server's secret key (SIGN-23).

    A plain hash of 6 digits is undone in seconds by trying every code. This one cannot
    be, without the secret key.
    """
    return salted_hmac("users.SignInCode", code, algorithm="sha256").hexdigest()


@sensitive_variables()
def _new_letter_code():
    """8 letters, from the operating system's secure random source (SIGN-16)."""
    return "".join(secrets.choice(CODE_LETTERS) for _place in range(CODE_LENGTH))


def _end_open_codes(codes):
    """Ends each of these codes that was not used yet.

    A code ends when it was made: in the past for every clock, so a device that types it
    at this very moment stays out.
    """
    codes.filter(used_at=None, ends_at__gt=timezone.now()).update(ends_at=F("created_at"))


def _end_the_one_before(record):
    """A new code ends the one before of its own kind (SIGN-8, SIGN-14, SIGN-17). So a
    stranger who asks for codes by email never ends the one an Owner got by phone."""
    same_kind = SignInCode.objects.filter(user=record.user_id, kind=record.kind)
    _end_open_codes(same_kind.exclude(pk=record.pk))


def _lets_in(record):
    """Whether this code may let its person in now: they are turned on, and their role
    signs in with this kind of code (SIGN-2, SIGN-33)."""
    membership = membership_of(record.user)
    if membership is None:
        return False
    return signs_in_by_email(membership.role) == (record.kind != CodeKind.FROM_OWNER)


@sensitive_variables()
def send_sign_in_code(email, key=None):
    """Emails a new code to the Owner with this email, if there is one (SIGN-4 to SIGN-9).

    `key` is made by the page that asks, and the code is saved under it. When the answer to
    the first send got lost on a weak signal, the same form sent again goes on with that
    code, and no second email goes out (SIGN-24). Once that code is used or ended, the form
    gets a new one.

    Answers with the code's record, or None when no code went out: no Owner has this
    email, they are turned off, or they asked too often. It never says which, so the
    page can give one answer.

    The email goes out inside the transaction. When it cannot, all of it is undone: the
    new code is gone, the one before still works, and nothing counts towards a limit
    (SIGN-12). Then it raises CodeNotSent.
    """
    owner = owner_by_email(email)
    if owner is None:
        return None
    with transaction.atomic():
        # Two asks at the same moment meet the limits one after the other.
        owner = User.objects.select_for_update(no_key=True).get(pk=owner.pk)
        # Read again after the lock: another Owner may have turned them off just now.
        if membership_of(owner) is None:
            return None
        # Under the lock too, so a second send waits for a first one that is still emailing.
        sent_before = SignInCode.objects.filter(pk=key).first()
        if sent_before is not None:
            is_theirs = sent_before.user_id == owner.pk and sent_before.kind == CodeKind.EMAIL
            if is_theirs and tries_left(sent_before):
                return sent_before
            key = None
        if not may_ask_for_code(owner):
            return None
        code = _new_email_code()
        now = timezone.now()
        record = SignInCode.objects.create(
            id=key or uuid.uuid7(),
            user=owner,
            kind=CodeKind.EMAIL,
            code_hash=code_hash(code),
            created_at=now,
            ends_at=now + CODE_TIME,
        )
        _end_the_one_before(record)
        _email_code(owner, code)
    return record


@sensitive_variables()
def make_phone_code(email):
    """A code for an Owner whom no email reaches, to give them by phone (SIGN-14).

    8 letters, typed in the one box on any device. It asks nothing of the emails: none has
    to have gone out, no limit of theirs counts, and a new one never ends it. Answers with
    the code and its record, or None when no Owner who is turned on has this email.
    """
    owner = owner_by_email(email)
    if owner is None:
        return None
    with transaction.atomic():
        # Never beside a Turn off: read again after the lock, as when a code is emailed.
        owner = User.objects.select_for_update(no_key=True).get(pk=owner.pk)
        if membership_of(owner) is None:
            return None
        code = _new_letter_code()
        now = timezone.now()
        record = SignInCode.objects.create(
            user=owner,
            kind=CodeKind.BY_PHONE,
            code_hash=code_hash(code),
            created_at=now,
            ends_at=now + CODE_TIME,
        )
        _end_the_one_before(record)
    return code, record


def _new_email_code():
    """6 digits, from the operating system's secure random source."""
    return f"{secrets.randbelow(1_000_000):06d}"


@sensitive_variables()
def _email_code(owner, code):
    """The code stands in the subject, so the phone's banner shows it (SIGN-6). The email
    names the business, and says never to share the code (SIGN-7)."""
    context = {
        "code": code,
        "business": membership_of(owner).business.name,
        "minutes": int(CODE_TIME.total_seconds() // 60),
    }
    subject = render_to_string("users/email/sign_in_code_subject.txt", context).strip()
    body = render_to_string("users/email/sign_in_code.txt", context)
    try:
        sent = send_mail(subject, body, None, [owner.email])
    except Exception as error:  # Any failure of any mail service.
        # Only the kind of failure: an error's text can hold the Owner's email.
        logger.error("A sign-in code email did not go out: %s", type(error).__name__)
        raise CodeNotSent from error
    if not sent:
        raise CodeNotSent


@sensitive_variables()
@transaction.atomic
def check_email_code(sign_in_code_id, code):
    """The record of the code this browser asked for, when `code` is right; otherwise None.

    A used, ended or unknown code is always wrong (SIGN-5). A wrong one counts one try,
    and the fifth ends the code (SIGN-11). The right one is used up.
    """
    record = (
        SignInCode.objects.select_for_update(no_key=True)
        .filter(pk=sign_in_code_id, kind=CodeKind.EMAIL)
        .first()
    )
    if not tries_left(record):
        return None
    now = timezone.now()
    if not constant_time_compare(record.code_hash, code_hash(code)):
        record.wrong_tries += 1
        if record.wrong_tries >= WRONG_CODES:
            record.ends_at = now
        record.save(update_fields=["wrong_tries", "ends_at"])
        return None
    if not _lets_in(record):
        return None
    record.used_at = now
    record.save(update_fields=["used_at"])
    return record


@sensitive_variables()
@transaction.atomic
def make_sign_in_code(business, key, new_key, *, by):
    """A code from an Owner for one person, saved under the key the page made (SIGN-15).

    `key` is the person's membership, and `by` the user who makes the code. Answers with
    the plain code, to be shown once and never kept, and its record. None when this
    new_key is saved already: the same tap sent twice. The code was shown in the first
    answer only, so a repeat never ends it and never shows one (SIGN-18).
    """
    # One new code at a time for a person, and never beside a Turn off, of them or of `by`.
    _lock_business(business)
    membership = get_object_or_404(people_of(business), pk=key)
    _refuse_if_turned_off(business, by)
    person = membership.user
    if membership_of(person) is None:
        raise ValidationError(_("This person is turned off. Turn them on first."))
    if signs_in_by_email(membership.role):
        raise ValidationError(_("An Owner signs in with their own email, never with this code."))
    code = _new_letter_code()
    now = timezone.now()
    record, made = save_once(
        SignInCode(
            id=new_key,
            user=person,
            kind=CodeKind.FROM_OWNER,
            made_by=by,
            code_hash=code_hash(code),
            created_at=now,
            ends_at=now + CODE_TIME,
        ),
        parent="user",
    )
    if not made:
        return None
    _end_the_one_before(record)
    return code, record


@sensitive_variables()
@transaction.atomic
def check_letter_code(typed):
    """The record of this code of 8 letters, from an Owner or by phone, when it lets a
    device in now; otherwise None, whatever the reason (SIGN-20). The right code is used up.

    It is found by its hash, under a lock: two devices that type one code at the same
    moment meet there, and the second finds it used (SIGN-22).
    """
    code = plain_code(typed)
    if code is None:
        return None
    now = timezone.now()
    record = (
        SignInCode.objects.select_for_update(no_key=True)
        .filter(kind__in=LETTER_KINDS, code_hash=code_hash(code), used_at=None, ends_at__gt=now)
        .first()
    )
    # The person is read after the lock, so one turned off by now stays out.
    if record is None or not _lets_in(record):
        return None
    record.used_at = now
    record.save(update_fields=["used_at"])
    return record
