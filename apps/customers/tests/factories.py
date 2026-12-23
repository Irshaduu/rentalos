"""Test data for customers (factory-boy, ADR-0015)."""

import factory
from factory.django import DjangoModelFactory

from apps.businesses.tests.factories import BusinessFactory
from apps.customers.models import Customer, Kind


class CustomerFactory(DjangoModelFactory):
    class Meta:
        model = Customer

    business = factory.SubFactory(BusinessFactory)
    name = factory.Sequence(lambda n: f"Sample Events {n}")
    kind = Kind.COMPANY
    # Plainly made up, and never one that a test types, like 90000 00001.
    phone = factory.Sequence(lambda n: f"+91{9000100000 + n}")
    place = "Sample Town"
