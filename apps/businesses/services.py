"""Changes every business record shares: a new record is saved once (docs/ARCHITECTURE.md)."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404


def save_once(record, *, parent=None):
    """Saves a new record once, however many times its form is sent.

    The page made the record's key when it opened the form, and put it in the form's
    address (a UUID7 key exists before saving, ADR-0008). So a double tap, or a second
    try after a weak signal, sends the same key, and PostgreSQL refuses a second copy.

    It answers with the record and whether this call saved it, like Django's
    get_or_create. A repeat gets the record saved first, with its first values, so a
    service with more to save, like a booking's lines, knows to skip that part.

    A key taken by a record of another business or branch answers "not found": it never
    shows that record, and never calls it saved. A record under a parent, like a payment
    under its booking, names its link as `parent`, so a key taken under another parent
    answers "not found" too.

    A record with no business, like a sign-in code, must name its parent: with no
    business to compare, its parent is the only guard.
    """
    if not hasattr(record, "business_id") and parent is None:
        raise ValueError(f"A {type(record).__name__} has no business, so name its parent.")
    # An address can be typed by hand, and only a UUID7 may become a key (ADR-0008).
    if record.pk.version != 7:
        raise Http404
    try:
        # The key is left to PostgreSQL: its check holds even when two sends meet.
        record.full_clean(exclude={"id"})
        # Its own savepoint, so a refused save leaves a bigger transaction working.
        with transaction.atomic():
            record.save(force_insert=True)
    except ValidationError, IntegrityError:
        # Either this key is saved already, or a real rule refused.
        # not for_business: a key is unique across businesses, and _place() checks the business.
        saved = type(record).objects.filter(pk=record.pk).first()
        if saved is None:
            raise
        if _place(saved) != _place(record) or _parent(saved, parent) != _parent(record, parent):
            raise Http404 from None
        return saved, False
    return record, True


def _parent(record, link):
    """The key of a record's parent, through its link; None when no link is named."""
    return getattr(record, record._meta.get_field(link).attname) if link else None


def _place(record):
    """A record's business and branch. A business-wide record has no branch, and a record
    with no business has neither: its parent keeps it in its place."""
    return getattr(record, "business_id", None), getattr(record, "branch_id", None)
