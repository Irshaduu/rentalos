"""The client's first rule, held against whatever the office does (docs/rules/availability.md).

A made-up office books, changes and cancels by chance, through the real services. Beside it stands
a slow count that knows only the rule: at no hour are more pieces promised than there are.

It is Saturday 12 December 2026, 10 in the morning.
"""

import random
from collections import Counter
from datetime import timedelta

import pytest

from apps.bookings.models import BookingLine, Status
from apps.bookings.services import Edit, PiecesShort
from apps.bookings.tests.conftest import at

pytestmark = pytest.mark.django_db

#: Every trip of these tests begins and ends on a full hour of four days.
START, HOURS = at(20), 96


def hour(number):
    return START + timedelta(hours=number)


class SlowCount:
    """The booked trips as plain numbers: {booking: (first hour, end hour, {item: pieces})}."""

    def __init__(self, owned):
        self.owned = owned
        self.trips = {}

    def fits(self, key, first, end, pieces):
        """Whether these pieces are free at each hour of the trip, for this booking."""
        others = [trip for other, trip in self.trips.items() if other != key]
        for at_hour in range(first, end):
            held = Counter()
            for start, stop, theirs in others:
                if start <= at_hour < stop:
                    held.update(theirs)
            if any(held[item] + count > self.owned[item] for item, count in pieces.items()):
                return False
        return True


def pick_trip(pick):
    first = pick.randrange(HOURS - 3)
    return first, pick.randrange(first + 2, min(first + 40, HOURS))


def times_of(first, end):
    """The boxes of a trip. The event is somewhere inside it, on one day."""
    return {
        "loading_at": hour(first),
        "setup_at": hour(first) + timedelta(minutes=30),
        "back_at": hour(end),
        "first_day": hour(first).date(),
        "last_day": hour(first).date(),
    }


def saved_trips(office):
    """What the database says is booked, in the shape of the slow count."""
    trips = {}
    lines = BookingLine.objects.for_business(office.business).for_branch(office.branch)
    for line in lines.filter(booking__status=Status.BOOKED, pieces__gt=0).select_related("booking"):
        booking = line.booking
        first, end = ((time - START) // timedelta(hours=1) for time in _trip(booking))
        trips.setdefault(booking.pk, (first, end, {}))[2][line.item_id] = line.pieces
    return trips


def _trip(booking):
    return booking.loading_at, booking.back_at


@pytest.mark.parametrize("seed", range(8))
def test_avail_13_no_piece_is_ever_promised_twice_and_none_is_refused_that_is_free(office, seed):
    pick = random.Random(seed)  # noqa: S311
    items = [office.item(pick.randrange(4, 12)) for _ in range(3)]
    by_key = {item.pk: item for item in items}
    owned = {item.pk: count for item, count in zip(items, office.owned(items), strict=True)}
    slow, answers = SlowCount(owned), Counter()

    def some_pieces():
        some = pick.sample(items, pick.randrange(1, 4))
        return {item.pk: pick.randrange(1, 7) for item in some}

    def new_one():
        """Booked at once, or an estimate first that is booked after."""
        first, end = pick_trip(pick)
        pieces = some_pieces()
        fits = slow.fits(None, first, end, pieces)
        given = {by_key[item]: count for item, count in pieces.items()}
        at_once = pick.random() < 0.5
        booking = None if at_once else office.make(given, **times_of(first, end))

        def save():
            if at_once:
                return office.booked(given, **times_of(first, end))
            return office.book(booking)[0]

        return fits, save, (first, end, pieces)

    def a_change():
        """Other pieces, another trip, or both."""
        key = pick.choice(list(slow.trips))
        first, end, pieces = slow.trips[key]
        changes, edits, wanted = {}, {}, dict(pieces)
        if pick.random() < 0.6:
            first, end = pick_trip(pick)
            changes = times_of(first, end)
        if pick.random() < 0.7:
            for item, count in some_pieces().items():
                wanted[item] = count if pick.random() < 0.8 else 0
            if any(wanted.values()):
                edits = {item: Edit(pieces.get(item, 0), count) for item, count in wanted.items()}
            else:
                wanted = dict(pieces)
        wanted = {item: count for item, count in wanted.items() if count}

        def save():
            return office.change(office.by_key(key), changes=changes, pieces=edits)[0]

        return slow.fits(key, first, end, wanted), save, (first, end, wanted)

    for _step in range(50):
        if slow.trips and pick.random() < 0.15:
            key = pick.choice(list(slow.trips))
            office.cancel(office.by_key(key))
            del slow.trips[key]
        else:
            act = a_change if slow.trips and pick.random() < 0.5 else new_one
            fits, save, trip = act()
            answers[act.__name__, fits] += 1
            if fits:
                slow.trips[save().pk] = trip
            else:
                with pytest.raises(PiecesShort):
                    save()

        assert saved_trips(office) == slow.trips
        for key, trip in slow.trips.items():
            assert slow.fits(key, *trip)

    # Or this test would prove nothing.
    assert min(answers[act, fits] for act in ("new_one", "a_change") for fits in (True, False)) > 0
