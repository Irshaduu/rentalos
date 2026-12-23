"""A list a lower app keeps, that the apps above it add to (ADR-0021)."""


class Sources:
    """Functions from upper apps that answer a question of a lower app.

    An app never imports one above it (ADR-0007), so the lower app keeps the list, and
    each upper app adds its function from the ready() of its apps.py. Beside its list, the
    lower app says what a function takes and gives back, and it calls them in one place.
    A source only reads. It is not a signal: nothing runs because something happened.

        # apps/stock/holds.py
        hold_sources = Sources()
        holds = [hold for source in hold_sources for hold in source(business, branch, items, now)]

        # apps/bookings/apps.py, in ready()
        hold_sources.add(booking_holds)
    """

    def __init__(self):
        self._sources = []

    def add(self, source):
        # Added twice, its pieces would be held twice.
        if source in self._sources:
            raise ValueError(f"{source.__qualname__} is a source of this list already.")
        self._sources.append(source)

    def __iter__(self):
        """Each source, in the order of the apps in INSTALLED_APPS."""
        return iter(self._sources)
