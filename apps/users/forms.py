"""Checks what was typed on the sign-in pages, on the Users screen and in Business details."""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator
from django.utils.translation import gettext_lazy as _

from apps.core.forms import ChangeForm, text_box
from apps.core.phones import PhoneFormField
from apps.core.pictures import PictureFormField
from apps.core.text import tidy_lines
from apps.users.models import BusinessDetails, Role, User
from apps.users.selectors import signs_in_by_email

WHOLE_EMAIL = _("Type the whole email, like name@example.com.")

validate_email = EmailValidator(message=WHOLE_EMAIL)


class WhoForm(forms.Form):
    """The one box of the sign-in page: a code of 8 letters, or an Owner's email (SIGN-36)."""

    who = forms.CharField(
        label=_("Your code, or your email"),
        max_length=254,
        widget=text_box(
            **{
                "class": "field__input field__input--code",
                "autocomplete": "username",
                "autocapitalize": "none",
                "spellcheck": "false",
                "autofocus": True,
            }
        ),
        error_messages={"required": _("Type your code, or your email.")},
    )

    def clean_who(self):
        """A slip in an email is said at once, so it never spends this browser's ask for a code
        (SIGN-10). It tells nothing about who is an Owner."""
        who = self.cleaned_data["who"]
        if "@" in who:
            validate_email(who)
        return who

    def is_email(self):
        """What has an @ in it is an email; anything else is a code (SIGN-36)."""
        return "@" in self.cleaned_data["who"]


class EmailCodeForm(forms.Form):
    """The 6 digits from an Owner's email. Spaces are dropped, so 482 915 is 482915."""

    code = forms.CharField(
        label=_("The code"),
        max_length=20,
        widget=text_box(
            **{
                "class": "field__input field__input--code",
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "autofocus": True,
            }
        ),
        error_messages={"required": _("Type the 6 digits from the email.")},
    )

    def clean_code(self):
        code = "".join(self.cleaned_data["code"].split())
        # Refused here, before the code is checked, so a slip spends no try (SIGN-11).
        if not re.fullmatch(r"[0-9]{6}", code):
            raise ValidationError(_("The code has 6 digits."))
        return code


class RoleChoice(forms.RadioSelect):
    """The roles as buttons. A role that signs in by email says so, and the page then shows the
    email's box (users.css)."""

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        if signs_in_by_email(value):
            option["attrs"]["data-by-email"] = True
        return option


class PersonForm(forms.Form):
    """What the two forms for a person share: their name and their role."""

    name = forms.CharField(
        label=_("Name"),
        # Their whole name stands in first_name.
        max_length=User._meta.get_field("first_name").max_length,
        widget=text_box(),
        error_messages={"required": _("Type the person's name.")},
    )
    role = forms.ChoiceField(
        label=_("Role"),
        choices=Role.choices,
        widget=RoleChoice,
        error_messages={"required": _("Pick a role.")},
    )


class NewUserForm(PersonForm):
    """A new person, with an email for a role that signs in with one (SIGN-37)."""

    email = forms.EmailField(
        label=_("Their own email"),
        required=False,
        # Never type="email": the browser would check it while it is hidden for another role.
        widget=text_box(inputmode="email", autocapitalize="none", spellcheck="false"),
        help_text=_("Their sign-in codes go there, so nobody else may read it."),
        error_messages={"invalid": WHOLE_EMAIL},
    )

    def clean(self):
        """For a role that never uses the email, the page hides its box (users.css). So an email
        half typed for another role is dropped, and never refused where nobody sees why."""
        typed = super().clean()
        role = typed.get("role")
        if role and not signs_in_by_email(role):
            self.errors.pop("email", None)
            typed["email"] = ""
        return typed


class EditUserForm(ChangeForm, PersonForm):
    """A person's name, and their role among those that sign in with a code from an Owner. A
    person who signs in by email keeps their role, so its box is left out (SIGN-40)."""

    def __init__(self, *args, role, **kwargs):
        super().__init__(*args, **kwargs)
        if signs_in_by_email(role):
            del self.fields["role"]
        else:
            self.fields["role"].choices = [
                (value, label) for value, label in Role.choices if not signs_in_by_email(value)
            ]


def _longest(column):
    return BusinessDetails._meta.get_field(column).max_length


def _tall_box():
    return forms.Textarea(attrs={"class": "field__input", "rows": 3, "autocomplete": "off"})


class LinesField(forms.CharField):
    """A box whose lines stay lines. It tidies them as it reads them, so a browser's own ends of
    lines never count as a change."""

    def to_python(self, value):
        return tidy_lines(super().to_python(value))


class BusinessDetailsForm(ChangeForm):
    """What the papers print about the business (PAPER-16). Only its name is needed."""

    name = forms.CharField(
        label=_("Name on the papers"),
        max_length=_longest("name"),
        widget=text_box(),
        error_messages={"required": _("Type the name of the business.")},
    )
    address = LinesField(
        label=_("Address"), max_length=_longest("address"), required=False, widget=_tall_box()
    )
    phone = PhoneFormField(label=_("Phone"), required=False)
    second_phone = PhoneFormField(label=_("Second phone, if any"), required=False)
    logo = PictureFormField(
        label=_("Logo, if any"),
        required=False,
        widget=forms.FileInput(attrs={"class": "field__input"}),
        help_text=_("A PNG or JPEG file."),
        error_messages=dict.fromkeys(
            ["invalid", "missing", "empty"],
            _("This file is not a logo we can open. Choose a PNG or JPEG file."),
        )
        | {
            "too_big": _("This logo is over 10 MB. Choose a smaller copy of it."),
            "too_many_pixels": _("This logo is over 16 million pixels. Choose a smaller copy."),
        },
    )
    no_logo = forms.BooleanField(label=_("Print no logo"), required=False)
    how_to_pay = forms.CharField(
        label=_("How to pay, on the bill"),
        max_length=_longest("how_to_pay"),
        required=False,
        widget=text_box(),
    )
    estimate_note = forms.CharField(
        label=_("Line at the foot of an estimate"),
        max_length=_longest("estimate_note"),
        required=False,
        widget=_tall_box(),
    )
    bill_note = forms.CharField(
        label=_("Line at the foot of a bill"),
        max_length=_longest("bill_note"),
        required=False,
        widget=_tall_box(),
    )

    def __init__(self, *args, details, **kwargs):
        boxes = self.base_fields.keys() - {"logo", "no_logo"}
        opened_with = {name: getattr(details, name) for name in boxes}
        super().__init__(*args, initial=opened_with, **kwargs)
        # With only these two named, an iPhone sends its own kind of photo as a JPEG.
        self.fields["logo"].widget.attrs["accept"] = "image/png,image/jpeg"
        if not details.logo:
            del self.fields["no_logo"]

    def changes(self):
        """What this person changed. `logo` is a new picture, or None to print none."""
        changes = super().changes()
        # A new logo wins over the tick.
        if changes.pop("no_logo", False):
            changes.setdefault("logo", None)
        return changes

    def ask_again_for_the_logo(self):
        """A good logo that came with a refused form is not in the form that goes back: no browser
        lets a page fill a file box. So its box says to choose it again."""
        if self.cleaned_data.get("logo"):
            self.add_error("logo", _("Choose the logo again. A refused form cannot bring it back."))
