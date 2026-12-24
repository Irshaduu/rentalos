"""The people who sign in, their place in the business, the codes that let them in, and what the
papers print about the business.

The rules: docs/rules/sign-in.md, docs/rules/roles.md and docs/rules/papers.md.
"""

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from apps.businesses.models import BranchModel, Business, BusinessModel, WrittenOnce
from apps.core.models import BaseModel
from apps.core.phones import PhoneField, in_kept_form


class User(BaseModel, AbstractUser):
    """A person who signs in: a user, never a staff record (docs/GLOSSARY.md).

    Made before any other app's first migration, so it can grow later without
    rebuilding the database. What a person may do comes from their membership. Django's
    own is_staff only lets a person into the Django admin; it never means the
    business's staff.

    Nobody in a business types a username or a password (SIGN-2). Their username is
    their key, because Django needs one, and their whole name stands in first_name.
    """

    # The lockout for the developer's password (SIGN-35): the wrong passwords in a row,
    # and when the last one came.
    wrong_passwords = models.PositiveSmallIntegerField(
        _("wrong passwords in a row"), default=0, db_default=0
    )
    last_wrong_password_at = models.DateTimeField(
        _("last wrong password at"), null=True, blank=True
    )

    class Meta:
        verbose_name = _("user")
        verbose_name_plural = _("users")
        constraints = [
            # Capitals never make a second username or a second email (SIGN-3).
            models.UniqueConstraint(
                Lower("username"),
                name="users_user_username_once",
                violation_error_message=_("Another user already has this username."),
            ),
            # Only an Owner has an email, so an empty one is left out.
            models.UniqueConstraint(
                Lower("email"),
                condition=~models.Q(email=""),
                name="users_user_email_once",
                violation_error_message=_("Another user already has this email."),
            ),
        ]

    @property
    def is_developer(self):
        """Runs the system, through the Django admin. Never a member of a business (SIGN-34)."""
        return self.is_staff or self.is_superuser

    def shown_name(self):
        """This person's name on every screen. The developer, who may have none, shows
        their username."""
        return self.get_full_name() or self.username


class Role(models.TextChoices):
    """The four roles, fixed in the code (ROLE-1). What each may do: each app's permissions.py."""

    OWNER = "owner", _("Owner")
    ACCOUNTANT = "accountant", _("Accountant")
    OFFICE_STAFF = "office_staff", _("Office Staff")
    GODOWN_MANAGER = "godown_manager", _("Godown Manager")


class Membership(BranchModel):
    """A user's place in the business, with their role (ROLE-2). Turned off, never deleted.

    One per user for now. A person in a second branch or business comes when one exists
    (ADR-0020).
    """

    # The rule of one per user has an index, which also finds the membership of a user.
    user = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", db_index=False, verbose_name=_("user")
    )
    role = models.CharField(_("role"), max_length=20, choices=Role)
    is_active = models.BooleanField(_("turned on"), default=True, db_default=True)
    # Empty until they first sign in (SIGN-39). Kept to a few minutes: note_visit().
    last_here_at = models.DateTimeField(_("last here at"), null=True, blank=True)

    class Meta(BranchModel.Meta):
        verbose_name = _("membership")
        verbose_name_plural = _("memberships")
        constraints = [
            *BranchModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["user"],
                name="users_membership_one_per_user",
                violation_error_message=_("This user already belongs to a business."),
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=Role.values), name="users_membership_role_known"
            ),
        ]

    def __str__(self):
        return f"{self.user.shown_name()} ({self.get_role_display()})"

    def clean(self):
        super().clean()
        if self.user_id and self.user.is_developer:
            raise ValidationError(
                {"user": _("The developer runs the system, and is never a member of a business.")}
            )


class CodeKind(models.TextChoices):
    """The kinds of code a person types to sign in (ADR-0019)."""

    # 6 digits, sent to an Owner's email.
    EMAIL = "email", _("Code by email")
    # 8 letters, made by an Owner for one person.
    FROM_OWNER = "from_owner", _("Code from an Owner")
    # 8 letters, made on the server for an Owner whom no email reaches (SIGN-14).
    BY_PHONE = "by_phone", _("Code by phone")


#: The kinds typed alone and found by their hash.
LETTER_KINDS = [CodeKind.FROM_OWNER, CodeKind.BY_PHONE]


class SignInCode(BaseModel):
    """A code that lets one device in, once (ADR-0019).

    Only its hash is kept, made with the server's secret key (SIGN-23). It belongs to a
    user, not to a business. A row stays after its use: an Owner's limits are counted
    from the rows (SIGN-9), and each says who let whom in, and when (SIGN-19).
    """

    user = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", db_index=False, verbose_name=_("user")
    )
    kind = models.CharField(_("kind"), max_length=10, choices=CodeKind)
    # The Owner who made it. Empty for a code by email, which nobody makes, and for one by
    # phone, which the developer makes on the server.
    made_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("made by"),
    )
    code_hash = models.CharField(_("code hash"), max_length=64)
    created_at = models.DateTimeField(_("made at"))
    # Ten minutes after it was made, or earlier: a newer code, or the fifth wrong try,
    # ends it at once.
    ends_at = models.DateTimeField(_("ends at"))
    wrong_tries = models.PositiveSmallIntegerField(_("wrong tries"), default=0, db_default=0)
    used_at = models.DateTimeField(_("used at"), null=True, blank=True)

    class Meta:
        verbose_name = _("sign-in code")
        verbose_name_plural = _("sign-in codes")
        indexes = [
            # The limits count an Owner's codes of the last hour (SIGN-9).
            models.Index(fields=["user", "-created_at"], name="users_code_user_recent"),
        ]
        constraints = [
            # A code of 8 letters is typed alone and found by its hash, so no two people
            # may ever hold the same one. Its index also finds it.
            models.UniqueConstraint(
                fields=["code_hash"],
                condition=models.Q(kind__in=LETTER_KINDS),
                name="users_code_of_letters_once",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=["email", "by_phone"], made_by__isnull=True)
                | models.Q(kind="from_owner", made_by__isnull=False),
                name="users_code_kind_and_maker",
                violation_error_message=_("Only a code from an Owner says who made it."),
            ),
        ]


class BusinessDetails(WrittenOnce, BusinessModel):
    """What every paper prints about the business. Each save is a new row, with who and when
    (PAPER-16), so a paper made last month keeps the details of its day (PAPER-3). The newest row
    counts: details_of().

    It is here and not in `businesses`, because it keeps who saved it.
    """

    name = models.CharField(
        _("name on the papers"), max_length=Business._meta.get_field("name").max_length
    )
    # The one text with several lines.
    address = models.CharField(_("address"), max_length=300, blank=True)
    phone = PhoneField(_("phone"), blank=True)
    second_phone = PhoneField(_("second phone"), blank=True)
    # A PNG that the server made (PAPER-18), or nothing.
    logo = models.BinaryField(_("logo"), blank=True, default=b"")
    how_to_pay = models.CharField(_("how to pay"), max_length=300, blank=True)
    estimate_note = models.CharField(
        _("line at the foot of an estimate"), max_length=300, blank=True
    )
    bill_note = models.CharField(_("line at the foot of a bill"), max_length=300, blank=True)
    made_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", verbose_name=_("made by")
    )
    made_at = models.DateTimeField(_("made at"))

    class Meta(BusinessModel.Meta):
        verbose_name = _("business details")
        verbose_name_plural = _("business details")
        constraints = [
            *BusinessModel.Meta.constraints,
            models.CheckConstraint(
                condition=in_kept_form("phone"), name="users_businessdetails_phone_kept_form"
            ),
            models.CheckConstraint(
                condition=in_kept_form("second_phone"),
                name="users_businessdetails_second_phone_kept_form",
            ),
        ]

    def __str__(self):
        return self.name
