"""Checks what was typed on the sign-in pages and on the Users screen."""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator
from django.utils.translation import gettext_lazy as _

from apps.core.forms import text_box
from apps.users.models import Role, User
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


class EditUserForm(PersonForm):
    """A person's name, and their role among those that sign in with a code from an Owner. A
    person who signs in by email keeps their role, so its box is left out (SIGN-40).

    Each box also sends, hidden, what it held when the page opened. So changes() says what this
    person changed, and not how the page differs from the record now."""

    def __init__(self, *args, role, **kwargs):
        super().__init__(*args, **kwargs)
        if signs_in_by_email(role):
            del self.fields["role"]
        else:
            self.fields["role"].choices = [
                (value, label) for value, label in Role.choices if not signs_in_by_email(value)
            ]
        for field in self.fields.values():
            field.show_hidden_initial = True

    def role_as_opened(self):
        """The hidden box with the role the page opened with. The template writes the roles one
        by one, so Django does not add it by itself."""
        return self["role"].as_hidden(only_initial=True)

    def changes(self):
        """Only what this person changed since the page opened."""
        return {name: self.cleaned_data[name] for name in self.changed_data}
