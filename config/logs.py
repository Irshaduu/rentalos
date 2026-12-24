"""How a server writes its log (ADR-0027): where the code broke, never whose data it was."""

import logging
import sys
import traceback


class NoCustomerData(logging.Formatter):
    """Writes an error with its kind and the lines of code it passed, and leaves out its own words.

    Those words can hold what a person typed. When a phone number is saved a second time, for one,
    PostgreSQL's error names the number.
    """

    def __init__(self):
        super().__init__("{levelname} {name}: {message}", style="{")

    def formatException(self, exc_info):
        error = exc_info[1]
        parts, seen = [], []
        # An error can come from itself (raise error from error), and that has no end.
        while error is not None and error not in seen:
            seen.append(error)
            lines = "".join(traceback.format_tb(error.__traceback__))
            parts.append(f"{lines}{type(error).__module__}.{type(error).__qualname__}")
            # The error it came from, chosen as Python itself does.
            hidden = error.__suppress_context__
            error = error.__cause__ or (None if hidden else error.__context__)
        return "\n\nThen, because of it:\n\n".join(reversed(parts))


def write_uncaught(kind, error, trace):
    """Writes an error that nobody caught, by the same rule. Python itself would print its words.

    The host keeps those: a migration that fails can name the customer it failed at.
    """
    print(NoCustomerData().formatException((kind, error, trace)), file=sys.stderr)
