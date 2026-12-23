"""What the forms of every app share: a text box, and how a refusal shows."""

from django import forms


def text_box(**attrs):
    """A text box in our look, with no suggestions from the browser unless a form asks."""
    return forms.TextInput(attrs={"class": "field__input", "autocomplete": "off", **attrs})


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
