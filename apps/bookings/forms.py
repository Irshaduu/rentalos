"""Checks what was typed about an estimate or a booking."""

import re
from datetime import datetime, timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.bookings.models import (
    PICK_WHY,
    Booking,
    BorrowedItem,
    FollowUp,
    StatusChange,
    Venue,
    WhyCancelled,
)
from apps.bookings.selectors import venues_for
from apps.core.forms import ChangeForm, LinesField, tall_box, text_box
from apps.core.money import MoneyFormField
from apps.core.phones import PhoneFormField
from apps.core.pieces import PiecesFormField
from apps.customers.models import Customer
from apps.customers.selectors import customers_of
from apps.stock.selectors import DAYS_AHEAD

PICK_A_DAY = _("Pick a day.")
PICK_A_TIME = _("Pick the day and the time.")
TWO_DAYS = _("Two days were picked. Save again for this one, or empty it and pick another.")

#: The usual days to call again, each so many days from today.
CALL_AGAIN = ((1, _("Tomorrow")), (3, _("In 3 days")), (7, _("In a week")))


#: A day further away than this, before or after today, is a slip in its year.
FAR_AWAY = timedelta(days=3650)


def _in_a_near_year(value):
    """A slip like 0026 or 20266 is said at once, and never worked with: the times of such a day
    may be outside what Python can hold. The two years ahead are looked at when it is saved
    (BOOK-3)."""
    day = value.date() if isinstance(value, datetime) else value
    if abs(day - timezone.localdate()) > FAR_AWAY:
        raise ValidationError(_("Look at the year."))


def _time_box(label, **more):
    return forms.DateTimeField(
        label=label,
        widget=forms.DateTimeInput(
            attrs={"class": "field__input", "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
        ),
        error_messages={"required": PICK_A_TIME, "invalid": PICK_A_TIME},
        **more,
    )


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

    back_at = _time_box(_("Back, expected"))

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


# ---------------------------------------------------------------------------
# New estimate, and Edit (typed_booking.py puts these together)

#: The most service staff one event can need.
MOST_STAFF = 999


def _day_box(label, **more):
    return forms.DateField(
        label=label,
        widget=forms.DateInput(attrs={"class": "field__input", "type": "date"}, format="%Y-%m-%d"),
        validators=[_in_a_near_year],
        error_messages={"required": PICK_A_DAY, "invalid": PICK_A_DAY},
        **more,
    )


def _length_of(model, column):
    return model._meta.get_field(column).max_length


class BookingForm(ChangeForm):
    """The event's details, in the order of a phone call: who, what and when and where, then what
    is known already (BOOK-3, BOOK-4, BOOK-19). The customer and the venue are picked on the page,
    which writes their keys itself. What cannot change any more has no box (BOOK-15)."""

    customer = forms.ModelChoiceField(
        label=_("Customer"),
        queryset=Customer.objects.none(),
        widget=text_box(),
        error_messages={
            "required": _("Pick the customer, or add a new one."),
            "invalid_choice": _("Pick the customer again."),
        },
    )
    event = forms.CharField(
        label=_("What is it"),
        max_length=_length_of(Booking, "event"),
        widget=text_box(),
        error_messages={"required": _("Type what the event is.")},
    )
    first_day = _day_box(_("Event date"))
    venue = forms.ModelChoiceField(
        label=_("Venue"),
        queryset=Venue.objects.none(),
        required=False,
        widget=text_box(),
        error_messages={"invalid_choice": _("Pick the venue again.")},
    )
    setup_at = _time_box(_("Setup"), validators=[_in_a_near_year])
    loading_at = _time_box(_("Loading"), validators=[_in_a_near_year])
    back_at = _time_box(_("Back, expected"), validators=[_in_a_near_year])
    last_day = _day_box(_("Last day of the event"))
    site_manager = forms.CharField(
        label=_("Site manager, if known"),
        max_length=_length_of(Booking, "site_manager"),
        required=False,
        widget=text_box(),
    )
    service_staff = PiecesFormField(
        label=_("Service staff needed, if any"),
        allow_zero=True,
        required=False,
        validators=[MaxValueValidator(MOST_STAFF, _("Type at most 999."))],
        error_messages={"invalid": _("Type how many as a whole number, like 8.")},
    )
    contact_name = forms.CharField(
        label=_("Contact at the venue, if any"),
        max_length=_length_of(Booking, "contact_name"),
        required=False,
        widget=text_box(),
    )
    contact_phone = PhoneFormField(label=_("Phone of the contact, if any"), required=False)
    note = forms.CharField(
        label=_("Note, if any"),
        max_length=_length_of(Booking, "note"),
        required=False,
        widget=tall_box(),
        help_text=_("The godown reads it too, so write no price here."),
    )
    for_godown = LinesField(
        label=_("For the godown, if anything"),
        max_length=_length_of(Booking, "for_godown"),
        required=False,
        widget=tall_box(rows=2),
        help_text=_(
            "It is printed on the Loading Sheet, like: Bring the long table. Write no price here."
        ),
    )

    def __init__(self, *args, business, customer=None, today, is_new, may_change, **kwargs):
        """`customer` is the one that is picked now: their homes are among the venues
        (VENUE-2). `may_change` is the boxes there are."""
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = customers_of(business)
        self.fields["venue"].queryset = venues_for(business, customer)
        last = today + timedelta(days=DAYS_AHEAD)
        for name in ("first_day", "last_day"):
            self.fields[name].widget.attrs["max"] = last.isoformat()
            if is_new:
                self.fields[name].widget.attrs["min"] = today.isoformat()
        for name in self.fields.keys() - may_change:
            del self.fields[name]
        if "for_godown" in self.fields and "loading_at" not in may_change:
            self.fields["for_godown"].help_text = _(
                "The load has left. Only the sheet of a second trip still prints this. "
                "Write no price here."
            )

    def clean_service_staff(self):
        return self.cleaned_data["service_staff"] or 0


class LineForm(ChangeForm):
    """The pieces of one item. Left empty, or 0, it is taken off (BOOK-18). `pieces_out` is how
    many of them have left the godown: they are on the truck, so it is never less (GODOWN-11)."""

    pieces = PiecesFormField(label=_("Pieces"), allow_zero=True, required=False)

    def __init__(self, *args, item, pieces_out=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.pieces_out = pieces_out
        pieces = self.fields["pieces"]
        pieces.label = _("Pieces of %(item)s") % {"item": item.name}
        pieces.widget.attrs["aria-label"] = pieces.label
        if pieces_out:
            # Where One less stops (static/js/stepper.js).
            pieces.widget.attrs["data-least"] = pieces_out

    def clean_pieces(self):
        pieces = self.cleaned_data["pieces"]
        if (pieces or 0) < self.pieces_out:
            raise ValidationError(
                _("%(pieces)s left the godown already, so it cannot be less."),
                params={"pieces": floatformat(self.pieces_out, "0g")},
            )
        return pieces


class BorrowedForm(ChangeForm):
    """One borrowed item (BORROW-1). With no pieces it is taken off, and the rest of it is asked for
    no more. Of one that has left, only the cost to us has a box (BOOK-15)."""

    name = forms.CharField(
        label=_("Borrowed item"),
        max_length=_length_of(BorrowedItem, "name"),
        widget=text_box(),
        error_messages={"required": _("Type what is borrowed.")},
    )
    lender = forms.CharField(
        label=_("Whose it is"),
        max_length=_length_of(BorrowedItem, "lender"),
        widget=text_box(),
        error_messages={"required": _("Type whose it is.")},
    )
    pieces = PiecesFormField(label=_("Pieces"), allow_zero=True, required=False)
    rent = MoneyFormField(label=_("Rent for one piece"))
    cost = MoneyFormField(label=_("Cost to us for one, if known"), allow_zero=True, required=False)

    def __init__(self, *args, is_new=False, only_cost=False, **kwargs):
        """One that is not saved yet sends no hidden opening values: nothing of it is there to
        compare with, and all of it is saved."""
        super().__init__(*args, **kwargs)
        self.is_new, self.only_cost = is_new, only_cost
        if only_cost:
            self.fields = {"cost": self.fields["cost"]}
        for field in self.fields.values():
            field.show_hidden_initial = not is_new

    def clean(self):
        typed = super().clean()
        if self.is_taken_off:
            self.errors.clear()
        return typed

    @property
    def is_taken_off(self):
        return not self.cleaned_data.get("pieces", True)


class VenueForm(forms.Form):
    """A venue that is not there yet, added in the middle of an estimate (VENUE-1, VENUE-2)."""

    name = forms.CharField(
        label=_("Name of the venue"),
        max_length=_length_of(Venue, "name"),
        widget=text_box(),
        error_messages={"required": _("Type the name of the venue.")},
    )
    town = forms.CharField(
        label=_("Town"),
        max_length=_length_of(Venue, "town"),
        widget=text_box(),
        error_messages={"required": _("Type the town.")},
    )
    is_home = forms.BooleanField(label=_("This is the customer's own home"), required=False)
