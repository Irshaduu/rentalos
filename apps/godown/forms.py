"""Checks what was typed in the godown."""

from itertools import groupby

from django import forms
from django.template.defaultfilters import floatformat
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.bookings.services import NOTHING_LOADED
from apps.core.money import MoneyFormField
from apps.core.pieces import PiecesFormField
from apps.godown.selectors import Counted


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
            self.fields[_box_of(part)] = _takes_zero(box)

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
        return _by_category([(line, self[_box_of(line)]) for line in self.load.lines])

    def borrowed(self):
        return [(one, self[_box_of(one)]) for one in self.load.borrowed]


def _box_of(part):
    return f"loaded-{part.pk}"


def _name_of(part):
    return part.item.name if hasattr(part, "item") else part.name


def _takes_zero(box):
    """A box for pieces where 0 is an answer: one tap less than 1 then shows 0, not an empty box
    (static/js/stepper.js). Its label is read out, because the page may show a shorter one."""
    box.widget.attrs |= {"aria-label": box.label, "data-takes-zero": True}
    return box


def _by_category(rows):
    """Rows that start with a line, under the category of its item."""
    return [
        (category, list(of_it))
        for category, of_it in groupby(rows, key=lambda row: row[0].item.category)
    ]


ALL, DIFFERS = "all", "differs"


class CountForm(forms.Form):
    """The return check: each line came back in full, or it differs and has its two numbers
    (GODOWN-12). Nothing is filled in, so nobody saves without counting. `load` is the LoadToCount.

    The name of each box says how many of its line went out. So when that changes while a person
    counts, only that line is open again, on the page and in what the device keeps (GODOWN-14). It
    says of which load too: when a Mark Out was undone and the booking left again, nothing that was
    typed for the load that never left fills the new count (GODOWN-12)."""

    # The two numbers are needed only when their line differs, which clean() looks at.
    use_required_attribute = False

    def __init__(self, *args, load, **kwargs):
        super().__init__(*args, **kwargs)
        self.load = load
        for part in load.parts:
            item = {"item": _name_of(part)}
            way = forms.ChoiceField(
                choices=[(ALL, _("All back")), (DIFFERS, _("Not all, or broken"))],
                widget=forms.RadioSelect,
                error_messages={"required": _("Count this line.")},
            )
            self.fields[self._box("way", part)] = way
            for number, label in (
                ("back", _("Came back, %(item)s")),
                ("broken", _("Of those, broken, %(item)s")),
            ):
                box = PiecesFormField(allow_zero=True, required=False, label=label % item)
                self.fields[self._box(number, part)] = _takes_zero(box)

    def clean(self):
        typed = super().clean()
        for part in self.load.parts:
            if typed.get(self._box("way", part)) == DIFFERS:
                self._check_numbers(part)
            else:
                # The page hides them, so what is in them is never refused.
                for number in ("back", "broken"):
                    self.errors.pop(self._box(number, part), None)
        if self.errors and any(
            name.startswith("way-") and name not in self.fields for name in self.data
        ):
            self.add_error(
                None, _("What went out changed meanwhile. Count the lines that are open again.")
            )
        return typed

    def _check_numbers(self, part):
        """More never came back than went out, nor more broken ones than came back (GODOWN-13)."""
        back_box, broken_box = self._box("back", part), self._box("broken", part)
        for box in (back_box, broken_box):
            if box not in self.errors and self.cleaned_data[box] is None:
                self.add_error(box, _("Type how many pieces."))
        back, broken = (self.cleaned_data.get(box) for box in (back_box, broken_box))
        if back is not None and back > part.pieces_out:
            said = _("Only %(n)s went out.") % {"n": floatformat(part.pieces_out, "0g")}
            self.add_error(back_box, said)
        elif None not in (back, broken) and broken > back:
            said = _("Only %(n)s came back.") % {"n": floatformat(back, "0g")}
            self.add_error(broken_box, said)

    def counts(self):
        """The Counted of each part, by its key."""
        return {part.pk: self._count_of(part) for part in self.load.parts}

    def _count_of(self, part):
        sent, typed = part.pieces_out, self.cleaned_data
        if typed[self._box("way", part)] == ALL:
            return Counted(sent, back=sent, broken=0)
        return Counted(sent, typed[self._box("back", part)], typed[self._box("broken", part)])

    def lines(self):
        """Each category with its lines, and the three boxes of each."""
        return _by_category([self._row(line) for line in self.load.lines])

    def borrowed(self):
        return [self._row(one) for one in self.load.borrowed]

    def _row(self, part):
        return (part, *(self[self._box(which, part)] for which in ("way", "back", "broken")))

    def _box(self, which, part):
        return f"{which}-{part.pk}-{part.pieces_out}-{self.load.first_out}"


class CameBackForm(forms.Form):
    """Missing pieces that came back: how many are whole, and how many are broken (GODOWN-19). An
    empty box is none."""

    whole = PiecesFormField(allow_zero=True, required=False, label=gettext_lazy("Came back whole"))
    broken = PiecesFormField(
        allow_zero=True, required=False, label=gettext_lazy("Came back broken")
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for box in self.fields.values():
            _takes_zero(box)

    def pieces(self):
        """What to save: {"whole": 2, "broken": 0}."""
        return {name: self.cleaned_data[name] or 0 for name in self.fields}


class FoundForm(forms.Form):
    """How many charged pieces came back whole after the final bill (GODOWN-21)."""

    pieces = PiecesFormField(label=gettext_lazy("How many came back whole"))


class GiveBackForm(forms.Form):
    """How many pieces of a borrowed item went back to their owner (BORROW-4)."""

    pieces = PiecesFormField(label=gettext_lazy("How many pieces"))


class BorrowedPriceForm(forms.Form):
    """What one piece of a borrowed item costs (GODOWN-23)."""

    price = MoneyFormField(label=gettext_lazy("What one piece costs"))
