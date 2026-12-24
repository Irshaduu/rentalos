"""The business, its branches and godowns, and the base of every business record (ADR-0014).

The rules: docs/rules/businesses.md.
"""

from django.db import models
from django.db.models.functions import Lower, Trim
from django.utils.translation import gettext_lazy as _

from apps.businesses.constraints import SameBusiness
from apps.core.models import BaseModel


class Business(BaseModel):
    """The rental business that uses the system, with all its branches (ADR-0012).

    Its records live in the models that build on BusinessModel.
    """

    # Long enough for a long legal name, which the papers print later.
    name = models.CharField(_("name"), max_length=150)

    class Meta:
        verbose_name = _("business")
        verbose_name_plural = _("businesses")

    def __str__(self):
        return self.name


class WrittenOnce(models.Model):
    """A row that says what happened, like a count change: written once, and never changed or
    deleted (ADR-0024). A wrong one is put right by a new row.

    It stands before the base of the record: class CountChange(WrittenOnce, BranchModel).
    BusinessQuerySet refuses the same for many rows at once. Changing one is a programmer's
    mistake, so it is a TypeError, which no page shows as a message on a form.
    """

    class Meta:
        abstract = True

    def save(self, **kwargs):
        # force_update on a new object would write over the saved row that has its key.
        if not self._state.adding or kwargs.get("force_update"):
            raise _written_once_error(type(self))
        super().save(**kwargs)

    def delete(self, using=None, keep_parents=False):
        raise _written_once_error(type(self))


def _written_once_error(model):
    return TypeError(f"A {model.__name__} is written once: add a new row, never change this one.")


class BusinessQuerySet(models.QuerySet):
    def for_business(self, business):
        """Only this business's records. Every query of a business model starts here (BUS-5)."""
        if not isinstance(business, Business):
            raise TypeError(f"for_business() needs a Business, not {business!r}.")
        return self.filter(business=business)

    # Django's own ways to change or delete many rows, each closed for rows written once.
    # bulk_update() goes through update().

    def update(self, **kwargs):
        self._refuse_written_once()
        return super().update(**kwargs)

    def delete(self):
        self._refuse_written_once()
        if not self.model.can_be_deleted:
            raise _never_deleted_error(self.model)
        return super().delete()

    # As on Django's own: a manager has no delete(), so nobody empties a table by a slip.
    delete.queryset_only = True

    def bulk_create(self, objs, *args, update_conflicts=False, **kwargs):
        if update_conflicts:
            self._refuse_written_once()
        return super().bulk_create(objs, *args, update_conflicts=update_conflicts, **kwargs)

    def _refuse_written_once(self):
        if issubclass(self.model, WrittenOnce):
            raise _written_once_error(self.model)


def _never_deleted_error(model):
    return TypeError(f"A {model.__name__} is never deleted: keep it, and mark it if it is over.")


class BusinessModel(BaseModel):
    """A record that belongs to one business (BUS-1). Every business model builds on it.

    It is never deleted (CONTRIBUTING.md), also when nothing links to it yet. Deleting one is a
    programmer's mistake, so it is a TypeError, as for WrittenOnce.

    The (business, id) pair is unique, so a link from another record can be
    checked to stay in the same business (SameBusiness, BUS-4). Its index also
    serves every "this business's records" query, so the link needs no index of
    its own. The link protects the business: it is never deleted while a record
    belongs to it (BUS-8).

    A model with its own constraints keeps these: its Meta builds on
    BusinessModel.Meta and starts its list with *BusinessModel.Meta.constraints.
    """

    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        verbose_name=_("business"),
    )

    objects = BusinessQuerySet.as_manager()

    #: True only for a record that a new one takes the place of. tests/test_business_records.py
    #: holds the list, with why.
    can_be_deleted = False

    class Meta:
        abstract = True
        # Django changes rows by itself through the base manager, as in
        # item.count_changes.add(row). So that one refuses a row written once too.
        base_manager_name = "objects"
        constraints = [
            models.UniqueConstraint(
                fields=["business", "id"], name="%(app_label)s_%(class)s_business_id"
            ),
        ]

    def delete(self, **kwargs):
        if not self.can_be_deleted:
            raise _never_deleted_error(type(self))
        return super().delete(**kwargs)


class Branch(BusinessModel):
    """A separate unit of the business, with its own godowns. One today (ADR-0012)."""

    name = models.CharField(_("name"), max_length=100)

    class Meta(BusinessModel.Meta):
        verbose_name = _("branch")
        verbose_name_plural = _("branches")
        constraints = [
            *BusinessModel.Meta.constraints,
            # One name whatever the case of its letters, or spaces at its ends (BUS-7).
            models.UniqueConstraint(
                Lower(Trim("name")),
                "business",
                name="businesses_branch_name_once",
                violation_error_message=_("This business already has a branch with this name."),
            ),
        ]

    def __str__(self):
        return self.name


class BranchQuerySet(BusinessQuerySet):
    def for_branch(self, branch):
        """Only this branch's records. A query on a record with a branch comes here right
        after for_business() (BUS-5)."""
        if not isinstance(branch, Branch):
            raise TypeError(f"for_branch() needs a Branch, not {branch!r}.")
        return self.filter(branch=branch)


class BranchModel(BusinessModel):
    """A record that belongs to one branch of its business (BUS-2).

    Each record knows its branch from the day it is made, so a second branch never
    changes a saved record. The branch stays inside the business, by PostgreSQL
    (SameBusiness), and is never deleted while a record belongs to it (BUS-8).

    A model with its own constraints keeps these, as on BusinessModel: its Meta
    builds on BranchModel.Meta and starts its list with *BranchModel.Meta.constraints.
    """

    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="+", verbose_name=_("branch")
    )

    objects = BranchQuerySet.as_manager()

    class Meta(BusinessModel.Meta):
        abstract = True
        constraints = [
            *BusinessModel.Meta.constraints,
            SameBusiness("branch", name="%(app_label)s_%(class)s_branch_same_business"),
        ]


class Godown(BranchModel):
    """A storage place of one branch (BUS-3). One today."""

    name = models.CharField(_("name"), max_length=100)

    class Meta(BranchModel.Meta):
        verbose_name = _("godown")
        verbose_name_plural = _("godowns")
        constraints = [
            *BranchModel.Meta.constraints,
            # So a record of this branch can be held to its own godowns (SameBranch).
            models.UniqueConstraint(fields=["branch", "id"], name="businesses_godown_branch_id"),
            # One name whatever the case of its letters, or spaces at its ends (BUS-7).
            models.UniqueConstraint(
                Lower(Trim("name")),
                "branch",
                name="businesses_godown_name_once",
                violation_error_message=_("This branch already has a godown with this name."),
            ),
        ]

    def __str__(self):
        return self.name
