"""Test data for bookings (factory-boy, ADR-0015)."""

import factory
from factory.django import DjangoModelFactory

from apps.bookings.models import Venue
from apps.businesses.tests.factories import BusinessFactory


class VenueFactory(DjangoModelFactory):
    """A hall. Give it a customer to make it that customer's own home."""

    class Meta:
        model = Venue

    business = factory.SubFactory(BusinessFactory)
    name = factory.Sequence(lambda n: f"Sample Hall {n}")
    town = "Sample Town"
