"""What the boxes for an amount and for a count of pieces share."""

from django.core.exceptions import ValidationError


class MustBeSent:
    """A box that was never sent refuses the whole form.

    None is a box never sent, and "" is a box left empty. A service gets only the answer of
    clean(), so it could not tell them apart, and a saved amount or count would be wiped. A
    form holds only what its role may change, so a right form always sends its boxes.
    """

    def clean(self, value):
        if value is None and not self.disabled:
            raise ValidationError(self.error_messages["required"], code="required")
        return super().clean(value)
