"""Test data for the godown (factory-boy, ADR-0015)."""

import uuid
from decimal import Decimal

import factory
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.tests.factories import (
    BookingFactory,
    BookingLineFactory,
    BorrowedItemFactory,
    OfABookingFactory,
)
from apps.businesses.tests.factories import BranchRecordFactory
from apps.godown.models import (
    BorrowedPrice,
    GivenBack,
    GoneKind,
    GonePieces,
    GoneStep,
    Out,
    OutLine,
    ReturnCheck,
    ReturnLine,
    SheetPrint,
    Step,
)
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


class ReturnCheckFactory(OfABookingFactory):
    """The count of a booking that is Back, written around the services, like OutFactory."""

    class Meta:
        model = ReturnCheck

    booking = factory.SubFactory(
        BookingFactory, branch=factory.SelfAttribute("..branch"), status=Status.BACK
    )
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class OfACountFactory(BranchRecordFactory):
    """The base of a row about one line of a count."""

    class Meta:
        abstract = True

    count = factory.SubFactory(ReturnCheckFactory, branch=factory.SelfAttribute("..branch"))
    line = factory.SubFactory(
        BookingLineFactory,
        branch=factory.SelfAttribute("..branch"),
        booking=factory.SelfAttribute("..count.booking"),
        pieces_out=12,
    )


class ReturnLineFactory(OfACountFactory):
    class Meta:
        model = ReturnLine

    sent = 12
    back = 10
    broken = 1


class GonePiecesFactory(OfACountFactory):
    class Meta:
        model = GonePieces

    kind = GoneKind.MISSING
    pieces = 2
    price = Decimal("3200.00")


class GoneStepFactory(BranchRecordFactory):
    class Meta:
        model = GoneStep

    gone = factory.SubFactory(GonePiecesFactory, branch=factory.SelfAttribute("..branch"))
    step = Step.CAME_BACK_WHOLE
    pieces = 1
    send_key = factory.LazyFunction(uuid.uuid7)
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class OfABorrowedItemFactory(BranchRecordFactory):
    """The base of a row about a borrowed item, on a booking that is Back."""

    class Meta:
        abstract = True

    borrowed = factory.SubFactory(
        BorrowedItemFactory,
        branch=factory.SelfAttribute("..branch"),
        booking=factory.SubFactory(
            BookingFactory, branch=factory.SelfAttribute("..branch"), status=Status.BACK
        ),
        pieces_out=1,
    )
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class BorrowedPriceFactory(OfABorrowedItemFactory):
    class Meta:
        model = BorrowedPrice

    price = Decimal("9000.00")


class GivenBackFactory(OfABorrowedItemFactory):
    class Meta:
        model = GivenBack

    pieces = 1
