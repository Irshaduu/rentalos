"""Shared by the tests of home. Their bookings are made as in the tests of bookings, on the same
Saturday 12 December 2026, at 10 in the morning."""

import pytest

from apps.bookings.tests.conftest import Office


@pytest.fixture
def office(db):
    return Office()
