"""Test data for the bills (factory-boy, ADR-0015)."""

import uuid
from decimal import Decimal

import factory
from django.utils import timezone

from apps.bills.models import Kind, Payment, Way
from apps.bookings.tests.factories import OfABookingFactory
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
