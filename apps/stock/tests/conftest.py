"""Shared by the tests of stock."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.businesses.tests.factories import GodownFactory
from apps.core.sources import Sources
from apps.stock import holds
from apps.stock.holds import Hold, HoldKind
from apps.users.tests.factories import UserFactory


@pytest.fixture
def branch(db):
    """A branch with its one godown, like today's."""
    return GodownFactory().branch


@pytest.fixture
def business(branch):
    return branch.business


@pytest.fixture
def person(db):
    return UserFactory()


@pytest.fixture
def hold_pieces(monkeypatch):
    """Holds pieces of an item, as the bookings do. Unless a test says when, they are held from
    yesterday, with no end."""
    held = []

    def source(business, branch, items, now):
        keys = {item.pk for item in items}
        return [hold for hold in held if hold.item in keys]

    sources = Sources()
    sources.add(source)
    monkeypatch.setattr(holds, "hold_sources", sources)

    def hold(item, pieces, kind=HoldKind.OUT, **when):
        times = {"starts": timezone.now() - timedelta(days=1), "ends": None} | when
        times.setdefault("back_at", times["ends"] or times["starts"])
        held.append(
            Hold(
                item=item.pk,
                pieces=pieces,
                kind=kind,
                booking=item.pk,
                number=1001,
                customer="Sample Events",
                event="Wedding",
                **times,
            )
        )

    return hold
