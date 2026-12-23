"""What the forms of every app share (apps/core/forms.py)."""

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from apps.core.forms import ChangeForm, point_at_the_problem, refuse, text_box
from apps.core.money import MoneyFormField


class ItemForm(forms.Form):
    name = forms.CharField(widget=text_box(autofocus=True))
    rent = forms.CharField(widget=text_box())


def typed(**data):
    form = ItemForm(data)
    form.is_valid()
    return form


def takes_the_keyboard(form):
    return [name for name, field in form.fields.items() if "autofocus" in field.widget.attrs]


def test_a_refusal_shows_beside_its_box_or_for_the_whole_form_when_it_has_no_such_box():
    form = typed(name="Chafing dish", rent="350")

    refuse(form, ValidationError({"rent": "Too low.", "branch": "Not yours."}))
    refuse(form, ValidationError("Turned off."))

    assert form.errors["rent"] == ["Too low."]
    assert form.non_field_errors() == ["Not yours.", "Turned off."]


def test_the_first_box_with_an_error_takes_the_keyboard():
    form = typed(name="Chafing dish", rent="")

    point_at_the_problem(form)

    assert takes_the_keyboard(form) == ["rent"]


def test_with_no_box_in_error_the_keyboard_stays_where_it_was():
    form = typed(name="Chafing dish", rent="350")

    point_at_the_problem(form)

    assert takes_the_keyboard(form) == ["name"]


# A form that changes a saved record


class RentForm(ChangeForm):
    name = forms.CharField()
    rent = MoneyFormField()


def test_a_change_is_what_this_person_changed_not_how_the_page_differs_from_the_record_now():
    # The page opened with 350, and someone else has saved 400 since.
    form = RentForm(
        {"name": "Chafing dish, 8 litre", "initial-name": "Chafing dish"}
        | {"rent": "350.00", "initial-rent": "350"},
        initial={"name": "Chafing dish", "rent": Decimal("400")},
    )

    assert form.is_valid()
    assert form.changes() == {"name": "Chafing dish, 8 litre"}


def test_a_box_written_by_hand_has_the_same_hidden_value_as_one_that_django_writes():
    form = RentForm(initial={"name": "Chafing dish", "rent": Decimal("350")})

    hidden = form.as_opened()

    assert list(hidden) == ["name", "rent"]
    assert 'name="initial-name" value="Chafing dish"' in hidden["name"]
    assert all(hidden[box.name] in str(box) for box in form)
