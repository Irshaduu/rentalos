"""The cards that the apps above add to a booking's page (ADR-0021): what is missing or broken from
the godown, and the payments from the bills. Also the next step, which stands at its place in Where
it is.

A function takes the booking, the person who looks and the moment, and gives back Cards. It only
reads. It checks itself what this person may see (ROLE-18): the page shows every card it gets.
"""

from dataclasses import dataclass

from apps.core.sources import Sources


@dataclass(frozen=True)
class Card:
    """One card of the page: its template, and what stands on it, there called `card`."""

    template: str
    shows: object
    #: Stands at the step where the booking is now, and not under the steps.
    at_the_step: bool = False
    #: Stands after the pieces, where the money is.
    after_the_pieces: bool = False


card_sources = Sources()


def cards_of(booking, user, now):
    return [card for source in card_sources for card in source(booking, user, now)]
