"""What the forms of every app share: a text box, saving only what changed, and how a refusal
shows."""

from django import forms

from apps.core.text import tidy_lines

#: The look of a box for a number: its digits line up at the right.
NUMBER_BOX = "field__input field__input--number"


def text_box(**attrs):
    """A text box in our look, with no suggestions from the browser unless a form asks."""
    return forms.TextInput(attrs={"class": "field__input", "autocomplete": "off", **attrs})


def tall_box(rows=3):
    """A box for a few lines."""
    return forms.Textarea(attrs={"class": "field__input", "rows": rows, "autocomplete": "off"})


class LinesField(forms.CharField):
    """A box whose lines stay lines. It tidies them as it reads them, so a browser's own ends of
    lines, two characters each, never count as a change or make the text too long."""

    def to_python(self, value):
        return tidy_lines(super().to_python(value))


class ChangeForm(forms.Form):
    """A form that changes a saved record. It saves only what this person changed, so two people
    with one record open never undo each other's work.

    Each box also sends, hidden, what it held when the page opened. So changes() says what this
    person changed, and not how the page differs from the record now. A box that a template
    writes by hand, like a row of radio buttons, writes its hidden value too:
    {{ form.as_opened.kind }}.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.show_hidden_initial = True

    def as_opened(self):
        """The hidden box of each name, with what it held when the page opened."""
        return {box.name: box.as_hidden(only_initial=True) for box in self}

    def changes(self):
        """Only what this person changed since the page opened."""
        return {name: self.cleaned_data[name] for name in self.changed_data}


def refuse(form, refusal):
    """Shows why a service refused: beside the box it is about, or for the whole form when it
    has no such box."""
    if not hasattr(refusal, "error_dict"):
        form.add_error(None, refusal)
        return
    for box, reasons in refusal.error_dict.items():
        form.add_error(box if box in form.fields else None, reasons)


def point_at_the_problem(form):
    """The first box with an error takes the keyboard when a refused form comes back, so a phone
    brings it into view."""
    first = next((name for name in form.fields if name in form.errors), None)
    if first is None:
        return
    for field in form.fields.values():
        field.widget.attrs.pop("autofocus", None)
    form.fields[first].widget.attrs["autofocus"] = True
