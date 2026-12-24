"""Checks what was typed in the godown."""

from itertools import groupby

from django import forms
from django.utils.translation import gettext as _

from apps.bookings.services import NOTHING_LOADED
from apps.core.pieces import PiecesFormField


class LoadedForm(forms.Form):
    """How many pieces of each line really left (GODOWN-7): more than were booked, fewer, or none.
    `load` is the WaitingLoad. Each box opens with what waits, and sends that along hidden, so the
    counts that a person typed are known from those that nobody touched."""

    def __init__(self, *args, load, **kwargs):
        super().__init__(*args, **kwargs)
        self.load = load
        for part in load.parts:
            label = _("Loaded, %(item)s") % {"item": _name_of(part)}
            box = PiecesFormField(
                allow_zero=True, label=label, initial=part.waiting, show_hidden_initial=True
            )
            # One tap less than 1 is the answer 0, not an empty box (static/js/stepper.js).
            box.widget.attrs |= {"aria-label": label, "data-takes-zero": True}
            self.fields[_box_of(part)] = box

    @classmethod
    def opened_again(cls, sent, *, load):
        """The form for a load that changed after its box was opened. Only the counts that this
        person typed stay in it. Every other line shows what waits now, so sending it again never
        undoes what somebody else changed (BOOK-16)."""
        boxes = {}
        for part in load.parts:
            box = _box_of(part)
            opened = f"initial-{box}"
            is_typed = box in sent and sent[box] != sent.get(opened)
            now = str(part.waiting)
            boxes[box] = sent[box] if is_typed else now
            boxes[opened] = sent.get(opened, now) if is_typed else now
        return cls(boxes, load=load)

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
