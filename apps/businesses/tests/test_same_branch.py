"""A link between two records of a branch stays inside it (SameBranch, BUS-4).

It is SameBusiness with the branch in place of the business, so only what differs is tested
here. The table is made inside the test's own transaction.
"""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, models, transaction
from django.db.migrations.writer import MigrationWriter
from django.test.utils import isolate_apps

from apps.businesses.constraints import SameBranch, SameBusiness
from apps.businesses.models import BranchModel, Godown
from apps.businesses.tests.factories import BranchFactory, GodownFactory


@pytest.fixture
def linked(db):
    """A record of a branch with a link to a godown."""
    with isolate_apps("apps.businesses"):

        class Planted(BranchModel):
            godown = models.ForeignKey(Godown, on_delete=models.PROTECT, related_name="+")

            class Meta(BranchModel.Meta):
                app_label = "businesses"
                constraints = [
                    *BranchModel.Meta.constraints,
                    SameBranch("godown", name="planted_godown_same_branch"),
                ]

        with connection.schema_editor() as editor:
            editor.create_model(Planted)
        yield Planted


@pytest.fixture
def branch(db):
    return BranchFactory()


def record_with_a_godown_of(model, branch, godowns_branch):
    godown = GodownFactory(branch=godowns_branch)
    return model(business=branch.business, branch=branch, godown=godown)


def test_bus_4_postgresql_refuses_a_link_to_another_branchs_record(linked, branch):
    other_branch = BranchFactory(business=branch.business)
    record = record_with_a_godown_of(linked, branch, other_branch)

    with pytest.raises(IntegrityError, match="same_branch"), transaction.atomic():
        record.save()
        connection.check_constraints()


def test_bus_4_postgresql_takes_a_link_inside_the_branch(linked, branch):
    record_with_a_godown_of(linked, branch, branch).save()

    connection.check_constraints()


def test_bus_4_the_check_before_saving_says_it_in_plain_words(linked, branch):
    other_branch = BranchFactory(business=branch.business)

    with pytest.raises(ValidationError) as refused:
        record_with_a_godown_of(linked, branch, other_branch).full_clean()

    assert refused.value.message_dict == {"godown": ["This belongs to another branch."]}


def test_migrations_tell_the_two_guards_apart():
    written, _imports = MigrationWriter.serialize(SameBranch("godown", name="a_name"))

    assert written == "apps.businesses.constraints.SameBranch(link='godown', name='a_name')"
    assert SameBranch("godown", name="a_name") != SameBusiness("godown", name="a_name")
