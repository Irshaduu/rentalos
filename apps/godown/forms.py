"""Checks what was typed in the godown."""

from itertools import groupby

from django import forms
from django.utils.translation import gettext as _

from apps.bookings.services import NOTHING_LOADED
from apps.core.pieces import PiecesFormField


class LoadedForm(forms.Form):
    """How many pieces of each line really left (GODOWN-7): more than were booked, fewer, or none.
    `load` is the WaitingLoad. Each box opens with what waits, or with what `typed` holds, when the
    load changed while somebody was typing."""

    def __init__(self, *args, load, typed=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.load = load
        for part in load.parts:
            label = _("Loaded, %(item)s") % {"item": _name_of(part)}
            box = PiecesFormField(allow_zero=True, label=label)
            box.initial = (typed or {}).get(_box_of(part), part.waiting)
            box.widget.attrs["aria-label"] = label
            self.fields[_box_of(part)] = box

    def clean(self):
        typed = super().clean()
        if self.load.parts and not self.errors and not any(typed.values()):
            self.add_error(None, NOTHING_LOADED)
        return typed

    def loaded(self):
        """The pieces of each part of the load, by its key."""
        return {part.pk: self.cleaned_data[_box_of(part)] for part in self.load.parts}

    def lines(self):
        """Each category with its lines, and the box of each."""
        rows = [(line, self[_box_of(line)]) for line in self.load.lines]
        return [
            (category, list(of_it))
            for category, of_it in groupby(rows, key=lambda row: row[0].item.category)
        ]

    def borrowed(self):
        return [(one, self[_box_of(one)]) for one in self.load.borrowed]


def _box_of(part):
    return f"loaded-{part.pk}"


def _name_of(part):
    return part.item.name if hasattr(part, "item") else part.name
