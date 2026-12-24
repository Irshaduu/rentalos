"""Test data for bookings (factory-boy, ADR-0015)."""

from datetime import timedelta
from decimal import Decimal

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.bookings.models import (
    Booking,
    BookingChange,
    BookingCounter,
    BookingLine,
    BorrowedItem,
    FollowUp,
    Status,
    StatusChange,
    Venue,
    What,
)
from apps.bookings.times import usual_times
from apps.businesses.tests.factories import BranchRecordFactory, BusinessFactory
from apps.customers.tests.factories import CustomerFactory
from apps.stock.tests.factories import ItemFactory
from apps.users.tests.factories import UserFactory


class VenueFactory(DjangoModelFactory):
    """A hall. Give it a customer to make it that customer's own home."""

    class Meta:
        model = Venue

    business = factory.SubFactory(BusinessFactory)
    name = factory.Sequence(lambda n: f"Sample Hall {n}")
    town = "Sample Town"


class BookingCounterFactory(BranchRecordFactory):
    class Meta:
        model = BookingCounter


def usual(which):
    """One of the usual times of the booking being made."""

    def time_of(booking):
        times = usual_times(booking.first_day, booking.last_day, timezone.now())
        return getattr(times, which)

    return factory.LazyAttribute(time_of)


class BookingFactory(BranchRecordFactory):
    """An estimate for an event in ten days, with no line yet, written around the services. A test
    of a rule makes its bookings with the services: see the office of conftest.py."""

    class Meta:
        model = Booking

    # Far above any number that the counter of a test gives.
    number = factory.Sequence(lambda n: 900001 + n)
    status = Status.ESTIMATE
    customer = factory.SubFactory(
        CustomerFactory, business=factory.SelfAttribute("..business_of_branch")
    )
    event = "Wedding"
    first_day = factory.LazyFunction(lambda: timezone.localdate() + timedelta(days=10))
    last_day = factory.SelfAttribute("first_day")
    venue = factory.SubFactory(VenueFactory, business=factory.SelfAttribute("..business_of_branch"))
    loading_at = usual("loading_at")
    setup_at = usual("setup_at")
    back_at = usual("back_at")


class OfABookingFactory(BranchRecordFactory):
    """The base of a factory whose record belongs to a booking of its own branch."""

    class Meta:
        abstract = True

    booking = factory.SubFactory(BookingFactory, branch=factory.SelfAttribute("..branch"))


class BookingLineFactory(OfABookingFactory):
    class Meta:
        model = BookingLine

    item = factory.SubFactory(ItemFactory, business=factory.SelfAttribute("..business_of_branch"))
    pieces = 12
    rent = Decimal("180.00")


class BorrowedItemFactory(OfABookingFactory):
    class Meta:
        model = BorrowedItem

    name = "Chocolate fountain"
    lender = "Another event group"
    pieces = 1
    rent = Decimal("2500.00")
    cost = Decimal("1500.00")


class FollowUpFactory(OfABookingFactory):
    """An open follow-up, for tomorrow."""

    class Meta:
        model = FollowUp

    call_on = factory.LazyFunction(lambda: timezone.localdate() + timedelta(days=1))


class StatusChangeFactory(OfABookingFactory):
    class Meta:
        model = StatusChange

    status = Status.ESTIMATE
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class BookingChangeFactory(OfABookingFactory):
    class Meta:
        model = BookingChange

    what = What.EVENT
    old_value = "Wedding"
    new_value = "Reception"
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


def move_to(booking, status, now):
    """Moves a saved booking to a status whose service comes with the godown and the bills, with
    the rows that service will write. Out: everything on it leaves at this moment."""
    booking.status = status
    booking.save(update_fields=["status"])
    StatusChangeFactory(booking=booking, branch=booking.branch, status=status, made_at=now)
    if status == Status.OUT:
        lines = BookingLine.objects.for_business(booking.business).for_branch(booking.branch)
        for line in lines.filter(booking=booking):
            line.pieces_out = line.pieces
            line.save(update_fields=["pieces_out"])
    return booking
