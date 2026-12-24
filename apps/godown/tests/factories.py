"""Test data for the godown (factory-boy, ADR-0015)."""

import factory
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.tests.factories import BookingFactory, BookingLineFactory, OfABookingFactory
from apps.businesses.tests.factories import BranchRecordFactory
from apps.godown.models import Out, OutLine, SheetPrint
from apps.users.tests.factories import UserFactory


class OutFactory(OfABookingFactory):
    """The load of a booking that is Out, written around the services. A test of a rule marks it
    with them: see the yard of conftest.py."""

    class Meta:
        model = Out

    booking = factory.SubFactory(
        BookingFactory, branch=factory.SelfAttribute("..branch"), status=Status.OUT
    )
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class OutLineFactory(BranchRecordFactory):
    class Meta:
        model = OutLine

    out = factory.SubFactory(OutFactory, branch=factory.SelfAttribute("..branch"))
    line = factory.SubFactory(
        BookingLineFactory,
        branch=factory.SelfAttribute("..branch"),
        booking=factory.SelfAttribute("..out.booking"),
        pieces_out=12,
    )
    booked = 12
    loaded = 12


class SheetPrintFactory(OfABookingFactory):
    """A print of a sheet that held something else, written around the service."""

    class Meta:
        model = SheetPrint

    booking = factory.SubFactory(
        BookingFactory, branch=factory.SelfAttribute("..branch"), status=Status.BOOKED
    )
    trip = 1
    copy = 1
    mark = "0" * 64
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)
