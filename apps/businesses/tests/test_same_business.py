"""A link stays inside its business (BUS-4, apps/businesses/constraints.py, ADR-0014).

These tests run on a throwaway table, made inside the test's own transaction, so
it is gone when the test ends. tests/test_business_records.py walks every real
link.
"""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, models, transaction
from django.db.migrations.writer import MigrationWriter
from django.test.utils import isolate_apps

from apps.businesses.constraints import SameBusiness
from apps.businesses.models import Branch, BusinessModel
from apps.businesses.tests.factories import BranchFactory, BusinessFactory


@pytest.fixture
def linked(db):
    """A business record with a link to a branch, which may be empty."""
    with isolate_apps("apps.businesses"):

        class Planted(BusinessModel):
            branch = models.ForeignKey(
                Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
            )

            class Meta(BusinessModel.Meta):
                app_label = "businesses"
                constraints = [
                    *BusinessModel.Meta.constraints,
                    SameBusiness("branch", name="%(app_label)s_%(class)s_branch_same_business"),
                ]

        with connection.schema_editor() as editor:
            editor.create_model(Planted)
        yield Planted


def the_constraint(model):
    (constraint,) = [c for c in model._meta.constraints if isinstance(c, SameBusiness)]
    return constraint


def constraints_in_postgresql(model):
    with connection.cursor() as cursor:
        return connection.introspection.get_constraints(cursor, model._meta.db_table)


def assert_postgresql_refuses(record):
    # PostgreSQL checks at the end of the transaction, so the check is asked for here.
    with pytest.raises(IntegrityError, match="same_business"), transaction.atomic():
        record.save()
        connection.check_constraints()


def test_bus_4_postgresql_refuses_a_link_to_another_businesss_record(linked):
    ours, theirs = BusinessFactory(), BusinessFactory()

    assert_postgresql_refuses(linked(business=ours, branch=BranchFactory(business=theirs)))


def test_bus_4_postgresql_takes_a_link_inside_the_business(linked):
    ours = BusinessFactory()

    linked(business=ours, branch=BranchFactory(business=ours)).save()

    connection.check_constraints()


def test_bus_4_postgresql_takes_an_empty_link(linked):
    linked(business=BusinessFactory(), branch=None).save()

    connection.check_constraints()


def test_bus_4_the_check_before_saving_refuses_it_in_plain_words(linked):
    ours, theirs = BusinessFactory(), BusinessFactory()
    record = linked(business=ours, branch=BranchFactory(business=theirs))

    with pytest.raises(ValidationError) as refused:
        record.full_clean()

    assert refused.value.message_dict == {"branch": ["This belongs to another business."]}


def test_bus_4_the_check_before_saving_takes_a_link_inside_the_business(linked):
    ours = BusinessFactory()

    linked(business=ours, branch=BranchFactory(business=ours)).full_clean()


def test_bus_4_the_check_before_saving_takes_an_empty_link(linked):
    linked(business=BusinessFactory(), branch=None).full_clean()


@pytest.mark.parametrize("left_out", ["business", "branch"])
def test_a_form_that_leaves_out_either_side_skips_the_check(linked, left_out):
    ours, theirs = BusinessFactory(), BusinessFactory()
    record = linked(business=ours, branch=BranchFactory(business=theirs))

    the_constraint(linked).validate(linked, record, exclude={left_out})


def test_migration_steps_remove_it_and_add_it_again(linked):
    constraint = the_constraint(linked)
    assert constraint.name in constraints_in_postgresql(linked)

    with connection.schema_editor() as editor:
        editor.remove_constraint(linked, constraint)
    assert constraint.name not in constraints_in_postgresql(linked)

    with connection.schema_editor() as editor:
        editor.add_constraint(linked, constraint)
    assert constraint.name in constraints_in_postgresql(linked)

    ours, theirs = BusinessFactory(), BusinessFactory()
    assert_postgresql_refuses(linked(business=ours, branch=BranchFactory(business=theirs)))


def test_migrations_can_write_it_down():
    written, imports = MigrationWriter.serialize(SameBusiness("branch", name="a_name"))

    assert written == "apps.businesses.constraints.SameBusiness(link='branch', name='a_name')"
    assert imports == {"import apps.businesses.constraints"}


def test_a_copy_equals_the_first_so_migrations_see_no_change():
    constraint = SameBusiness("branch", name="a_name")

    assert constraint.clone() == constraint


@pytest.mark.parametrize(
    "other",
    [SameBusiness("godown", name="a_name"), SameBusiness("branch", name="another_name"), "a_name"],
)
def test_another_link_or_name_is_a_change(other):
    assert SameBusiness("branch", name="a_name") != other
