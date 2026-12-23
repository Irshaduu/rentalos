"""The base that every model in our apps builds on."""

import uuid

from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import models
from django.db.models.functions import UUID7


class BaseModel(models.Model):
    """Gives a model its key: a UUID7 (ADR-0008).

    Python makes the key when the record is created, so records can be linked
    to each other before they are saved, one by one or in bulk. PostgreSQL
    makes one for a row added outside Django. A UUID7 never repeats on any
    server, so a business can move from one server to another.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUID7(), editable=False)

    #: Pairs of what a constraint says when it refuses, and the box it is about. A constraint on
    #: more than one column belongs to no box, so Django would say it over the whole form.
    said_beside = ()

    class Meta:
        abstract = True

    def validate_constraints(self, exclude=None):
        try:
            super().validate_constraints(exclude=exclude)
        except ValidationError as refused:
            errors = refused.error_dict
            for error in errors.pop(NON_FIELD_ERRORS, []):
                errors.setdefault(self._box_of(error), []).append(error)
            raise ValidationError(errors) from None

    def _box_of(self, error):
        # Compared one by one, never looked up: a translated text has another hash in each
        # language.
        boxes = (box for words, box in self.said_beside if words == error.message)
        return next(boxes, NON_FIELD_ERRORS)
