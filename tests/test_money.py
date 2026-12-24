"""Every money column has the one size and its check, and every number box is right (ADR-0028)."""

from decimal import Decimal

import pytest
from django import forms
from django.db import models
from django.test.utils import isolate_apps

from apps.core.models import BaseModel
from apps.core.money import DECIMAL_PLACES, MAX_DIGITS, MoneyField, MoneyFormField
from apps.core.pieces import PiecesFormField

A_FLOAT = "a float column: a float cannot hold paise exactly"
WORKED_OUT = (
    "a money column PostgreSQL works out: a total is worked out when it is read (CONTRIBUTING.md)"
)
NOT_MONEY = "a decimal column that is not a MoneyField"
NOT_THE_SIZE = "not the one size: leave out max_digits and decimal_places"
REFUSES_EMPTY = (
    "its box may be left empty, which means 0, and this column refuses 0: "
    "add allow_zero=True, or null=True"
)
ABOVE_ZERO_CHECK = (
    "add to its Meta: models.CheckConstraint(condition=models.Q(amount__gt=0), name=...)"
)
NOT_NEGATIVE_CHECK = (
    "add to its Meta: models.CheckConstraint(condition=models.Q(amount__gte=0), name=...)"
)

A_LIMIT_EACH_WAY = (
    "it goes both ways, so add to its Meta a check with how far: "
    "models.CheckConstraint(condition=models.Q(amount__gt=-10, amount__lt=10), name=...)"
)

A_NUMBER_BOX = "a number box: use a text box with inputmode (CONTRIBUTING.md)"
NOT_THE_MONEY_BOX = "a decimal box that is not MoneyFormField, so it reads 2_95 as 295"
NOT_THE_PIECES_BOX = "a whole number box that is not PiecesFormField, so it reads 4.0 as 4"


def money_problems(model):
    """What is wrong with a model's number columns, by column. Empty when all is right."""
    return {
        field.name: problem
        for field in model._meta.concrete_fields
        if (problem := column_problem(field))
    }


def column_problem(field):
    """What is wrong with one column, or None when it is right."""
    worked_out = isinstance(field, models.GeneratedField)
    column = field.output_field if worked_out else field
    if isinstance(column, models.FloatField):
        return A_FLOAT
    if not isinstance(column, models.DecimalField):
        return None
    if worked_out:
        return WORKED_OUT
    if not isinstance(column, MoneyField):
        return NOT_MONEY
    if (column.max_digits, column.decimal_places) != (MAX_DIGITS, DECIMAL_PLACES):
        return NOT_THE_SIZE
    if column.blank and not column.null and not column.allow_zero:
        return REFUSES_EMPTY
    return check_problem(column)


def check_problem(column):
    """A money column's check in Meta must match its kind, so PostgreSQL has the same rule."""
    checks = [
        constraint.condition
        for constraint in column.model._meta.constraints
        if isinstance(constraint, models.CheckConstraint)
    ]
    if column.allow_negative:
        return (
            None
            if any(has_a_limit_each_way(column, check) for check in checks)
            else (A_LIMIT_EACH_WAY)
        )
    lookup = f"{column.name}__{'gte' if column.allow_zero else 'gt'}"
    if models.Q(**{lookup: 0}) in checks:
        return None
    return f"add to its Meta: models.CheckConstraint(condition=models.Q({lookup}=0), name=...)"


def has_a_limit_each_way(column, check):
    """Whether this check says how low and how high the column may go, and both at once."""
    lookups = {part[0] for part in check.children if isinstance(part, tuple)}
    lowest = {f"{column.name}__gt", f"{column.name}__gte"}
    highest = {f"{column.name}__lt", f"{column.name}__lte"}
    is_both = check.connector == models.Q.AND and not check.negated
    return is_both and bool(lookups & lowest) and bool(lookups & highest)


def box_problem(field):
    """What is wrong with one field on a form, or None when it is right."""
    if isinstance(field.widget, forms.NumberInput):
        return A_NUMBER_BOX
    if isinstance(field, MoneyFormField | PiecesFormField):
        return None
    if isinstance(field, forms.DecimalField | forms.FloatField):
        return NOT_THE_MONEY_BOX
    if isinstance(field, forms.IntegerField):
        return NOT_THE_PIECES_BOX
    return None


def test_bill_1_every_money_column_in_our_apps_has_its_size_and_its_check(our_models):
    problems = {model._meta.label: money_problems(model) for model in our_models}

    assert {label: found for label, found in problems.items() if found} == {}


def test_every_box_for_a_number_on_a_form_is_right(our_forms):
    problems = {
        f"{form.__name__}.{name}": problem
        for form in our_forms
        for name, field in form.base_fields.items()
        if (problem := box_problem(field))
    }

    assert problems == {}


def planted_with(column, condition=None):
    """A model with this column and at most one check, with no table behind it."""

    class Planted(BaseModel):
        amount = column

        class Meta:
            app_label = "core"
            constraints = (
                [models.CheckConstraint(condition=condition, name="planted_check")]
                if condition
                else []
            )

    return Planted


def generated(output_field):
    return models.GeneratedField(
        expression=models.F("id"), output_field=output_field, db_persist=True
    )


@isolate_apps("apps.core")
@pytest.mark.parametrize(
    ("column", "condition", "problem"),
    [
        pytest.param(MoneyField(), None, ABOVE_ZERO_CHECK, id="no check"),
        pytest.param(
            MoneyField(allow_zero=True), None, NOT_NEGATIVE_CHECK, id="a charge, no check"
        ),
        pytest.param(
            MoneyField(),
            models.Q(amount__gte=0),
            ABOVE_ZERO_CHECK,
            id="the check lets zero in, the column does not",
        ),
        pytest.param(
            MoneyField(allow_zero=True),
            models.Q(amount__gt=0),
            NOT_NEGATIVE_CHECK,
            id="the check refuses zero, the column does not",
        ),
        pytest.param(
            MoneyField(allow_zero=True),
            models.Q(other__gte=0),
            NOT_NEGATIVE_CHECK,
            id="the check is about another column",
        ),
        pytest.param(
            MoneyField(max_digits=10), models.Q(amount__gt=0), NOT_THE_SIZE, id="another size"
        ),
        pytest.param(
            MoneyField(allow_negative=True), None, A_LIMIT_EACH_WAY, id="both ways, no check"
        ),
        pytest.param(
            MoneyField(allow_negative=True),
            models.Q(amount__gt=-10),
            A_LIMIT_EACH_WAY,
            id="both ways, with a limit on one side",
        ),
        pytest.param(
            MoneyField(allow_negative=True),
            models.Q(amount__gt=-10) | models.Q(amount__lt=10),
            A_LIMIT_EACH_WAY,
            id="both ways, with limits that let everything in",
        ),
        pytest.param(
            MoneyField(blank=True, default=Decimal("0")),
            models.Q(amount__gt=0),
            REFUSES_EMPTY,
            id="an empty box means 0, and the column refuses 0",
        ),
        pytest.param(
            models.DecimalField(max_digits=12, decimal_places=2),
            None,
            NOT_MONEY,
            id="a plain decimal column",
        ),
        pytest.param(models.FloatField(), None, A_FLOAT, id="a float column"),
        pytest.param(generated(models.FloatField()), None, A_FLOAT, id="a worked out float"),
        pytest.param(
            generated(MoneyField()), models.Q(amount__gt=0), WORKED_OUT, id="a worked out amount"
        ),
    ],
)
def test_a_wrong_column_is_caught(column, condition, problem):
    assert money_problems(planted_with(column, condition)) == {"amount": problem}


@isolate_apps("apps.core")
@pytest.mark.parametrize(
    ("column", "condition"),
    [
        pytest.param(MoneyField(), models.Q(amount__gt=0), id="money that moved"),
        pytest.param(MoneyField(allow_zero=True), models.Q(amount__gte=0), id="a charge"),
        pytest.param(
            MoneyField(allow_zero=True, blank=True, default=Decimal("0")),
            models.Q(amount__gte=0),
            id="a charge whose box may be left empty",
        ),
        pytest.param(
            MoneyField(allow_zero=True, null=True, blank=True),
            models.Q(amount__gte=0),
            id="a price that may be empty",
        ),
        pytest.param(
            MoneyField(allow_negative=True),
            models.Q(amount__gt=-10, amount__lt=10),
            id="a round-off, with how far it goes each way",
        ),
        pytest.param(models.IntegerField(), None, id="a whole number is not money"),
        pytest.param(generated(models.IntegerField()), None, id="a worked out whole number"),
    ],
)
def test_a_right_column_passes(column, condition):
    assert money_problems(planted_with(column, condition)) == {}


@pytest.mark.parametrize(
    ("box", "problem"),
    [
        pytest.param(forms.DecimalField(), A_NUMBER_BOX, id="Django's decimal box"),
        pytest.param(forms.IntegerField(), A_NUMBER_BOX, id="Django's whole number box"),
        pytest.param(
            MoneyFormField(widget=forms.NumberInput), A_NUMBER_BOX, id="our box made a number box"
        ),
        pytest.param(
            forms.DecimalField(widget=forms.TextInput),
            NOT_THE_MONEY_BOX,
            id="a decimal text box that is not ours",
        ),
        pytest.param(
            forms.FloatField(widget=forms.TextInput), NOT_THE_MONEY_BOX, id="a float text box"
        ),
        pytest.param(
            forms.IntegerField(widget=forms.TextInput),
            NOT_THE_PIECES_BOX,
            id="a whole number text box that is not ours",
        ),
    ],
)
def test_a_wrong_box_is_caught(box, problem):
    assert box_problem(box) == problem


@pytest.mark.parametrize("box", [MoneyFormField(), PiecesFormField(), forms.CharField()])
def test_a_right_box_passes(box):
    assert box_problem(box) is None
