"""Checks what was typed about an estimate or a booking."""

import re
from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import PICK_WHY, FollowUp, StatusChange, Venue, WhyCancelled
from apps.core.forms import ChangeForm, tall_box, text_box

PICK_A_DAY = _("Pick a day.")
PICK_A_TIME = _("Pick the day and the time.")
TWO_DAYS = _("Two days were picked. Save again for this one, or empty it and pick another.")

#: The usual days to call again, each so many days from today.
CALL_AGAIN = ((1, _("Tomorrow")), (3, _("In 3 days")), (7, _("In a week")))


class FollowUpForm(forms.Form):
    """After a call: when to call again, and what the customer said (FOLLOW-2). The first usual day
    is picked already, so a day that is typed counts more than that one. Next to any other usual
    day it is a second answer, and is refused. The page itself lets only the last one stand
    (static/bookings/call_day.js)."""

    when = forms.DateField(
        label=_("When"),
        required=False,
        widget=forms.RadioSelect,
        error_messages={"invalid": PICK_A_DAY},
    )
    call_on = forms.DateField(
        label=_("Or pick a day"),
        required=False,
        widget=forms.DateInput(attrs={"class": "field__input", "type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": PICK_A_DAY},
    )
    said = forms.CharField(
        label=_("What they said, if you want"),
        max_length=FollowUp._meta.get_field("said").max_length,
        required=False,
        widget=tall_box(),
    )

    def __init__(self, *args, booking, today, **kwargs):
        super().__init__(*args, **kwargs)
        # The days themselves are sent, so a page left open over midnight saves the day it showed.
        days = [(today + timedelta(days=n), word) for n, word in CALL_AGAIN]
        usual = [(day, word) for day, word in days if day <= booking.first_day]
        # On the day of the event only today is left.
        usual = usual or [(today, _("Today"))]
        self.fields["when"].widget.choices = [(day.isoformat(), word) for day, word in usual]
        self.fields["when"].initial = usual[0][0]
        self.fields["call_on"].widget.attrs |= {
            "min": today.isoformat(),
            "max": booking.first_day.isoformat(),
        }

    def clean(self):
        typed = super().clean()
        day, usual = typed.get("call_on"), typed.get("when")
        if day and usual not in (None, day, self.fields["when"].initial):
            # The box comes back with only the day that was typed.
            self.data = self.data.copy()
            del self.data["when"]
            self.add_error("call_on", TWO_DAYS)
            return typed
        typed["call_on"] = day or usual
        if not typed["call_on"] and not self.errors:
            self.add_error("call_on", PICK_A_DAY)
        return typed


class CancelForm(forms.Form):
    """Why an estimate or a booking is cancelled, from the list (BOOK-20)."""

    why = forms.ChoiceField(
        label=_("Why"),
        choices=WhyCancelled.choices,
        widget=forms.RadioSelect,
        error_messages={"required": PICK_WHY, "invalid_choice": PICK_WHY},
    )
    note = forms.CharField(
        label=_("Note, if you want"),
        max_length=StatusChange._meta.get_field("note").max_length,
        required=False,
        widget=text_box(),
    )


class TimeBackForm(forms.Form):
    """When a load that is Out comes back now (GODOWN-10)."""

    back_at = forms.DateTimeField(
        label=_("Back, expected"),
        widget=forms.DateTimeInput(
            attrs={"class": "field__input", "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
        ),
        error_messages={"required": PICK_A_TIME, "invalid": PICK_A_TIME},
    )

    def __init__(self, *args, now, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["back_at"].widget.attrs["min"] = f"{timezone.localtime(now):%Y-%m-%dT%H:%M}"


class MapLinkForm(ChangeForm):
    """The map link of a venue (VENUE-3)."""

    map_link = forms.CharField(
        label=_("Google Maps link"),
        widget=text_box(inputmode="url"),
        help_text=_(
            "In Google Maps, tap Share, then Copy link, and paste it here. Every booking at this "
            "place then has it."
        ),
        error_messages={"required": _("Paste the link.")},
    )

    def __init__(self, *args, venue, **kwargs):
        super().__init__(*args, initial={"map_link": venue.map_link}, **kwargs)

    def clean_map_link(self):
        """Only the link of what was pasted: some phones share the name of the place with it."""
        typed = self.cleaned_data["map_link"]
        found = re.search(r"https://\S+", typed)
        link = found.group() if found else typed
        Venue._meta.get_field("map_link").run_validators(link)
        return link
