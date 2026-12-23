"""One box for every count of pieces (apps/core/pieces.py)."""

import pytest
from django import forms
from django.core.exceptions import ValidationError

from apps.core.pieces import PiecesFormField

WHOLE_NUMBER = "Type the pieces as a whole number, like 48, with no commas."
TOO_MANY = "One box takes at most 99999 pieces."
AT_LEAST_ONE = "Type at least 1 piece."
HOW_MANY = "Type how many pieces."


@pytest.mark.parametrize(
    ("typed", "pieces"),
    [("1", 1), ("48", 48), ("  48  ", 48), ("99999", 99999), ("048", 48), ("0000048", 48)],
)
def test_the_box_takes_a_whole_number(typed, pieces):
    assert PiecesFormField().clean(typed) == pieces


@pytest.mark.parametrize(
    ("typed", "words"),
    [
        pytest.param("2,000", WHOLE_NUMBER, id="a comma: 1,00 would become 100"),
        pytest.param("1_000", WHOLE_NUMBER, id="an underscore: Python reads it as 1000"),
        pytest.param("4.0", WHOLE_NUMBER, id="a point: Django's own box reads it as 4"),
        pytest.param("4.5", WHOLE_NUMBER, id="half a piece"),
        pytest.param("1e3", WHOLE_NUMBER, id="a power of ten"),
        pytest.param("-4", WHOLE_NUMBER, id="a minus"),
        pytest.param("+4", WHOLE_NUMBER, id="a plus"),
        pytest.param("48 pieces", WHOLE_NUMBER, id="a word after it"),
        pytest.param("4 8", WHOLE_NUMBER, id="a space inside"),
        pytest.param("\u0d67\u0d68\u0d69", WHOLE_NUMBER, id="Malayalam digits: Python reads 123"),
        pytest.param("100000", TOO_MANY, id="six digits"),
        pytest.param("9" * 40000, TOO_MANY, id="a very long line of digits"),
        pytest.param("0", AT_LEAST_ONE, id="zero"),
        pytest.param("", HOW_MANY, id="empty"),
        pytest.param("   ", HOW_MANY, id="only spaces"),
    ],
)
def test_the_box_refuses_in_plain_words(typed, words):
    with pytest.raises(ValidationError) as refused:
        PiecesFormField().clean(typed)

    assert refused.value.messages == [words]


@pytest.mark.parametrize("typed", ["0", "00"])
def test_a_box_that_allows_zero_takes_it(typed):
    assert PiecesFormField(allow_zero=True).clean(typed) == 0


def test_a_box_that_allows_zero_still_refuses_a_minus():
    with pytest.raises(ValidationError) as refused:
        PiecesFormField(allow_zero=True).clean("-1")

    assert refused.value.messages == [WHOLE_NUMBER]


def test_a_box_that_may_be_left_empty_says_nothing_was_typed_never_zero():
    assert PiecesFormField(allow_zero=True, required=False).clean("") is None


@pytest.mark.parametrize("required", [True, False])
def test_a_box_never_sent_is_refused_on_every_kind(required):
    # A service gets only the answer, so it could not tell this from a box left empty.
    with pytest.raises(ValidationError) as refused:
        PiecesFormField(required=required).clean(None)

    assert refused.value.messages == [HOW_MANY]


class CountForm(forms.Form):
    pieces = PiecesFormField()


def test_a_disabled_box_is_not_sent_and_keeps_its_count():
    form = CountForm({}, initial={"pieces": 48})
    form.fields["pieces"].disabled = True

    assert form.is_valid()
    assert form.cleaned_data == {"pieces": 48}


@pytest.mark.parametrize(("typed", "changed"), [("48", []), (" 048 ", []), ("49", ["pieces"])])
def test_the_box_knows_when_it_changed(typed, changed):
    assert CountForm({"pieces": typed}, initial={"pieces": 48}).changed_data == changed


@pytest.mark.parametrize("typed", ["2,000", "abc", "048"])
def test_what_a_person_typed_comes_back_as_it_was_typed(typed):
    assert CountForm({"pieces": typed})["pieces"].value() == typed


def test_the_box_is_a_text_box_for_a_number_keypad():
    html = str(CountForm(initial={"pieces": 1000})["pieces"])

    assert 'type="text"' in html
    assert 'inputmode="numeric"' in html
    # A saved count is ready to type over, with no comma.
    assert 'value="1000"' in html
    assert "min=" not in html
