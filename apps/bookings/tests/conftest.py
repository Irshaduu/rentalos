"""Shared by the tests of bookings."""

import uuid
from datetime import date, datetime, timedelta

import pytest
from django.utils import timezone

from apps.bookings.models import BookingLine, Status
from apps.bookings.selectors import find_booking, look_at_bookings
from apps.bookings.services import (
    cancel_booking,
    change_booking,
    make_estimate,
    make_it_a_booking,
)
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.bookings.times import usual_times
from apps.businesses.tests.factories import GodownFactory
from apps.customers.tests.factories import CustomerFactory
from apps.stock.models import Why
from apps.stock.selectors import pieces_owned
from apps.stock.services import change_count
from apps.stock.tests.factories import item_with
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory, UserFactory


def at(day, hour=0, minute=0):
    """A time in December 2026, in India. Day 32 is 1 January."""
    first = datetime(2026, 12, 1, hour, minute, tzinfo=timezone.get_default_timezone())
    return first + timedelta(days=day - 1)


def on(day):
    """A day in December 2026."""
    return date(2026, 12, 1) + timedelta(days=day - 1)


#: The moment of these tests: Saturday 12 December 2026, 10 in the morning.
NOW = at(12, 10)


class Office:
    """A branch with its godown, and a person who works there. It makes bookings through the real
    services, with the usual answers unless a test gives others."""

    def __init__(self, branch=None):
        self.branch = GodownFactory(branch=branch).branch if branch else GodownFactory().branch
        self.business = self.branch.business
        self.place = (self.business, self.branch)
        self.person = UserFactory()
        self.customer = CustomerFactory(business=self.business)
        self.venue = VenueFactory(business=self.business)

    def item(self, pieces=10, **values):
        return item_with(pieces, self.branch, **values)

    def owned(self, items):
        """How many pieces there are of each item, in this order."""
        owned = pieces_owned(*self.place, items)
        return [owned[item.pk] for item in items]

    def make(self, pieces, day=20, *, key=None, now=NOW, booked=False, borrowed=None, **typed):
        """An estimate for an event on this day of December, of {item: pieces}."""
        first_day = typed.pop("first_day", on(day))
        last_day = typed.pop("last_day", first_day)
        times = usual_times(first_day, last_day, now or NOW)
        boxes = {
            "customer": self.customer,
            "event": "Wedding",
            "venue": self.venue,
            "first_day": first_day,
            "last_day": last_day,
            "loading_at": times.loading_at,
            "setup_at": times.setup_at,
            "back_at": times.back_at,
        } | typed
        booking, _saved_now = make_estimate(
            *self.place,
            key or uuid.uuid7(),
            self.person,
            pieces={item.pk: count for item, count in pieces.items()},
            borrowed=borrowed,
            booked=booked,
            now=now,
            **boxes,
        )
        return booking

    def booked(self, pieces, day=20, **more):
        return self.make(pieces, day, booked=True, **more)

    def trip(self, pieces, loading_at, back_at, *, booked=True, **more):
        """A booking with this trip: the event is on the day it comes back."""
        day = timezone.localdate(back_at)
        setup_at = loading_at + (back_at - loading_at) / 2
        times = {"loading_at": loading_at, "setup_at": setup_at, "back_at": back_at}
        return self.make(pieces, first_day=day, booked=booked, **times, **more)

    def out(self, pieces, left_at, back_at, **more):
        """A booking that left at this moment, and is not back yet."""
        booking = self.trip(pieces, left_at, back_at, **{"now": left_at} | more)
        return move_to(booking, Status.OUT, left_at)

    def lose(self, item, pieces):
        """Takes pieces out of the stock as lost, also when that leaves a booking short."""
        change_count(
            *self.place,
            uuid.uuid7(),
            self.person,
            item=item,
            pieces=pieces,
            why=Why.LOST,
            warned=True,
        )

    def book(self, booking, now=NOW):
        return make_it_a_booking(*self.place, booking.pk, self.person, now=now)

    def change(self, booking, now=NOW, **what):
        return change_booking(*self.place, booking.pk, self.person, now=now, **what)

    def cancel(self, booking, why="called_off", now=NOW, **more):
        return cancel_booking(*self.place, booking.pk, self.person, why=why, now=now, **more)

    def by_key(self, key):
        return find_booking(*self.place, key)

    def saved(self, booking):
        """The booking as it is saved now."""
        return self.by_key(booking.pk)

    def look(self, booking, now=NOW):
        return look_at_bookings(*self.place, [self.saved(booking)], now)[booking.pk]

    def lines(self, booking):
        """The pieces of each line, those taken off too, by the name of its item."""
        lines = BookingLine.objects.for_business(self.business).for_branch(self.branch)
        return dict(lines.filter(booking=booking).values_list("item__name", "pieces"))

    def short(self, booking, now=NOW):
        """How many pieces each short line lacks, by the name of its item."""
        return {one.line.item.name: one.look.short for one in self.look(booking, now).short}


@pytest.fixture
def office(db):
    return Office()


@pytest.fixture
def signed_in(client, office):
    """Signs this browser in as a person of the office with this role."""

    def sign_in(role=Role.OFFICE_STAFF):
        member = MembershipFactory(branch=office.branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in
