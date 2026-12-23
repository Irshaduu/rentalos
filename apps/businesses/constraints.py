"""A link from one business record to another stays inside its business, and a link between two
records of a branch inside that branch (BUS-4, ADR-0014)."""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.utils import DEFAULT_DB_ALIAS
from django.utils.translation import gettext_lazy as _


class SameBusiness(models.BaseConstraint):
    """A two-column foreign key: this record's (business, link) to the target's (business, id).

    So PostgreSQL refuses a booking of business A that points at a customer of
    business B. Django cannot write one from models.py: its ForeignObject makes no
    database constraint (ADR-0014). The target's unique (business, id) pair comes
    from BusinessModel.

    PostgreSQL checks it at the end of the transaction, like Django's own foreign
    keys. full_clean() checks first and says it in plain words; a form that leaves
    out the business never reaches this check, so its choices come from
    for_business(). An empty link passes: PostgreSQL skips a key with an empty side.
    """

    #: What the two records must share.
    shared = "business"
    default_violation_error_message = _("This belongs to another business.")

    def __init__(self, link, *, name):
        self.link = link
        super().__init__(name=name)

    def constraint_sql(self, model, schema_editor):
        quote = schema_editor.quote_name

        def shared_and(field):
            shared = field.model._meta.get_field(self.shared)
            return f"{quote(shared.column)}, {quote(field.column)}"

        link = model._meta.get_field(self.link)
        target = link.related_model
        return (
            f"CONSTRAINT {quote(self.name)} FOREIGN KEY ({shared_and(link)}) "
            f"REFERENCES {quote(target._meta.db_table)} ({shared_and(target._meta.pk)}) "
            "DEFERRABLE INITIALLY DEFERRED"
        )

    def create_sql(self, model, schema_editor):
        table = schema_editor.quote_name(model._meta.db_table)
        return f"ALTER TABLE {table} ADD {self.constraint_sql(model, schema_editor)}"

    def remove_sql(self, model, schema_editor):
        table = schema_editor.quote_name(model._meta.db_table)
        return f"ALTER TABLE {table} DROP CONSTRAINT {schema_editor.quote_name(self.name)}"

    def validate(self, model, instance, exclude=None, using=DEFAULT_DB_ALIAS):
        if exclude and {self.shared, self.link} & set(exclude):
            return
        if getattr(instance, model._meta.get_field(self.link).attname) is None:
            return
        shared = instance._meta.get_field(self.shared).attname
        if getattr(getattr(instance, self.link), shared) != getattr(instance, shared):
            raise ValidationError({self.link: self.get_violation_error_message()})

    def deconstruct(self):
        path, args, kwargs = super().deconstruct()
        kwargs["link"] = self.link
        return path, args, kwargs

    def __eq__(self, other):
        return type(other) is type(self) and self.deconstruct() == other.deconstruct()


class SameBranch(SameBusiness):
    """The same for two records of a branch: (branch, link) to the target's (branch, id). So a
    count change can never sit in another branch than its godown.

    The target needs a unique (branch, id) pair of its own.
    """

    shared = "branch"
    default_violation_error_message = _("This belongs to another branch.")
