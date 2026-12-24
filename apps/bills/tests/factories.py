"""Test data for the bills (factory-boy, ADR-0015)."""

import uuid
from decimal import Decimal

import factory
from django.utils import timezone

from apps.bills.models import (
    BillCounter,
    Charge,
    ExtraCharge,
    FinalBill,
    FinalBillLine,
    Kind,
    LineKind,
    Payment,
    Way,
)
from apps.bookings.models import Status
from apps.bookings.tests.factories import BookingFactory, OfABookingFactory
from apps.businesses.tests.factories import BranchRecordFactory
from apps.users.tests.factories import UserFactory


class PaymentFactory(OfABookingFactory):
    """Money received by UPI today, written around the services. A test of a rule adds its payments
    with the services: see the desk of conftest.py."""

    class Meta:
        model = Payment

    kind = Kind.RECEIVED
    way = Way.UPI
    amount = Decimal("500.00")
    paid_on = factory.LazyFunction(timezone.localdate)
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)
    send_key = factory.LazyFunction(uuid.uuid7)


class ExtraChargeFactory(OfABookingFactory):
    class Meta:
        model = ExtraCharge

    charge = Charge.TRANSPORT
    amount = Decimal("1500.00")


class BillCounterFactory(BranchRecordFactory):
    class Meta:
        model = BillCounter

    financial_year = 2026


class FinalBillFactory(OfABookingFactory):
    """The final bill of a booking that is Billed, with no line yet, written around the service. A
    test of a rule makes it with the service: see the till of conftest.py."""

    class Meta:
        model = FinalBill

    booking = factory.SubFactory(
        BookingFactory, branch=factory.SelfAttribute("..branch"), status=Status.BILLED
    )
    # Of a year in which no service gives a number.
    number = factory.Sequence(lambda n: f"99-00/{n + 1:04d}")
    customer = factory.SelfAttribute("booking.customer.name")
    event = factory.SelfAttribute("booking.event")
    first_day = factory.SelfAttribute("booking.first_day")
    last_day = factory.SelfAttribute("booking.last_day")
    venue = factory.LazyAttribute(lambda bill: str(bill.booking.venue))
    discount = Decimal(0)
    round_off = Decimal(0)
    made_by = factory.SubFactory(UserFactory)
    made_at = factory.LazyFunction(timezone.now)


class FinalBillLineFactory(BranchRecordFactory):
    class Meta:
        model = FinalBillLine

    bill = factory.SubFactory(FinalBillFactory, branch=factory.SelfAttribute("..branch"))
    place = factory.Sequence(lambda n: n + 1)
    kind = LineKind.RENT
    category = "Serving Vessels"
    name = factory.Sequence(lambda n: f"Item {n}")
    pieces = 12
    price = Decimal("180.00")
    amount = Decimal("2160.00")
