"""Shared by the tests of home. Their bookings are made as in the tests of bookings, on the same
Saturday 12 December 2026, at 10 in the morning."""

import pytest

from apps.godown.tests.conftest import Yard


@pytest.fixture
def office(db):
    """The office, with the loads of its godown."""
    return Yard()
