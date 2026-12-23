"""A row that says what happened is written once (WrittenOnce, ADR-0024).

These tests run on a throwaway table, made inside the test's own transaction.
tests/test_business_records.py walks every real one.
"""

import pytest
from django.db import IntegrityError, connection, models, transaction
from django.test.utils import isolate_apps

from apps.businesses.models import BranchModel, WrittenOnce
from apps.businesses.services import save_once
from apps.businesses.tests.factories import BranchFactory


@pytest.fixture
def change_model(db):
    with isolate_apps("apps.businesses"):

        class Parent(BranchModel):
            class Meta(BranchModel.Meta):
                app_label = "businesses"

        class Change(WrittenOnce, BranchModel):
            # A named other side, like item.count_changes, so a test can come from there.
            parent = models.ForeignKey(Parent, on_delete=models.PROTECT, related_name="changes")
            note = models.CharField(max_length=20)

            class Meta(BranchModel.Meta):
                app_label = "businesses"

        with connection.schema_editor() as editor:
            editor.create_model(Parent)
            editor.create_model(Change)
        yield Change


def new_parent(change_model, branch):
    parent_model = change_model._meta.get_field("parent").related_model
    return parent_model.objects.create(business=branch.business, branch=branch)


@pytest.fixture
def new_change(change_model):
    branch = BranchFactory()
    parent = new_parent(change_model, branch)

    def make(**values):
        given = {"parent": parent, "note": "first"} | values
        return change_model(business=branch.business, branch=branch, **given)

    return make


@pytest.fixture
def change(new_change):
    saved = new_change()
    saved.save()
    return saved


def test_a_row_is_written_and_read_back(change_model, change):
    assert change_model.objects.for_business(change.business).get().note == "first"


def test_a_row_is_saved_once_like_any_new_record(new_change):
    row = new_change()

    assert save_once(row) == (row, True)
    assert save_once(new_change(id=row.id, note="second"))[0].note == "first"


def test_many_rows_are_written_in_one_go(change_model, new_change):
    change_model.objects.bulk_create([new_change(), new_change()])

    assert change_model.objects.count() == 2


def change_it(row):
    row.note = "second"
    row.save()


def change_it_after_reading(row):
    change_it(type(row).objects.get(pk=row.pk))


def change_one_column(row):
    row.note = "second"
    row.save(update_fields=["note"])


def change_all(row):
    type(row).objects.update(note="second")


def change_by_update_or_create(row):
    type(row).objects.update_or_create(pk=row.pk, defaults={"note": "second"})


def change_in_bulk(row):
    row.note = "second"
    type(row).objects.bulk_update([row], ["note"])


def same_key(row):
    """A new row that carries the key of a saved one."""
    return type(row)(
        id=row.id, business=row.business, branch=row.branch, parent=row.parent, note="second"
    )


def write_over_in_bulk(row):
    type(row).objects.bulk_create(
        [same_key(row)], update_conflicts=True, update_fields=["note"], unique_fields=["id"]
    )


def write_over_with_a_new_row(row):
    same_key(row).save(force_update=True)


def move_to_another_parent(row):
    # Django's add() changes the rows through the model's base manager, not through objects.
    new_parent(type(row), row.branch).changes.add(row)


def change_through_the_base_manager(row):
    type(row)._base_manager.update(note="second")


def delete_it(row):
    row.delete()


def delete_all(row):
    type(row).objects.all().delete()


@pytest.mark.parametrize(
    "wrong",
    [
        change_it,
        change_it_after_reading,
        change_one_column,
        change_all,
        change_by_update_or_create,
        change_in_bulk,
        write_over_in_bulk,
        write_over_with_a_new_row,
        move_to_another_parent,
        change_through_the_base_manager,
        delete_it,
        delete_all,
    ],
)
def test_no_way_to_change_or_delete_a_row(change_model, change, wrong):
    # Read before: add() moves the row in memory first, and only then asks the database.
    parent_id = change.parent_id

    with pytest.raises(TypeError, match="A Change is written once"), transaction.atomic():
        wrong(change)

    saved = change_model.objects.get()
    assert (saved.note, saved.parent_id) == ("first", parent_id)


@pytest.mark.parametrize("how", [{}, {"update_fields": ["note"]}])
def test_a_new_row_under_a_used_key_never_writes_over_the_saved_one(
    change_model, change, new_change, how
):
    with pytest.raises(IntegrityError), transaction.atomic():
        new_change(id=change.id, note="second").save(**how)

    assert change_model.objects.get().note == "first"


def test_a_manager_has_no_delete_like_djangos_own(change_model):
    assert not hasattr(change_model.objects, "delete")


def test_a_template_can_never_call_a_way_to_change_rows(change_model):
    # Django's templates skip a method that changes data only when it is marked.
    queryset = change_model.objects.all()

    assert queryset.update.alters_data and queryset.delete.alters_data
    assert change_model.save.alters_data and change_model.delete.alters_data


def test_any_other_record_still_changes(db):
    branch = BranchFactory(name="Main")

    type(branch).objects.for_business(branch.business).update(name="Second")
    branch.refresh_from_db()

    assert branch.name == "Second"
