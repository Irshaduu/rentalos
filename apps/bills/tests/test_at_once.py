"""Two people with one booking's money at the same moment (docs/rules/bills.md, BILL-20).

Each call has its own thread and its own connection to PostgreSQL. Which one comes first is left to
chance, so these run a few times.
"""

import uuid
from functools import partial

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bills.tests.conftest import cash, upi
from apps.bookings.models import Status
from apps.bookings.paid import paid_so_far
from apps.bookings.tests.conftest import NOW
from apps.bookings.tests.test_at_once import split, tables_locked
from apps.core.tests.at_once import at_once

pytestmark = pytest.mark.django_db(transaction=True)

TIMES = 4


def test_bill_20_a_double_tap_at_one_moment_saves_each_way_once(desk, booking):
    for turn in range(1, TIMES + 1):
        key = uuid.uuid7()

        answers = at_once(*[partial(desk.pay, booking, cash(200), upi(300), key=key)] * 3)

        assert sorted(saved_now for _rows, saved_now in answers) == [False, False, True]
        assert desk.paid(booking) == 500 * turn


def test_bill_20_two_payments_at_one_moment_both_count(desk, booking):
    for turn in range(1, TIMES + 1):
        answers = at_once(
            partial(desk.pay, booking, cash(200)), partial(desk.pay, booking, cash(1))
        )

        assert split(answers)[1] == []
        assert desk.paid(booking) == 201 * turn


def test_bill_19_two_people_who_correct_one_payment_at_one_moment_leave_one_right_one(
    desk, booking
):
    for _ in range(TIMES):
        before = desk.paid(booking)
        (wrong,), _now = desk.pay(booking, cash(5000))

        answers = at_once(
            partial(desk.correct, wrong, cash(7)), partial(desk.correct, wrong, cash(7))
        )

        (done,), (refused,) = split(answers)
        assert done[1]
        assert isinstance(refused, ValidationError)
        assert desk.paid(booking) == before + 7


def test_bill_20_a_double_tap_on_a_correction_corrects_once(desk, booking):
    for turn in range(1, TIMES + 1):
        (wrong,), _now = desk.pay(booking, cash(5000))
        key = uuid.uuid7()

        answers = at_once(*[partial(desk.correct, wrong, cash(7), key=key)] * 3)

        assert sorted(done_now for _right, done_now in answers) == [False, False, True]
        assert desk.paid(booking) == 7 * turn


def test_book_21_a_cancel_and_a_payment_at_one_moment_never_miss_each_other(desk):
    """Either the money is there when the booking is cancelled, and the person is told, or the
    payment is refused."""
    dish = desk.item(100)
    for _ in range(TIMES):
        booking = desk.booked({dish: 1})

        def cancel_and_look(booking=booking):
            desk.cancel(booking)
            return paid_so_far(*desk.place, [booking])[booking.pk]

        told, paid = at_once(cancel_and_look, partial(desk.pay, booking, cash(300)))

        assert desk.saved(booking).status == Status.CANCELLED
        if isinstance(paid, ValidationError):
            assert (told, desk.paid(booking)) == (0, 0)
        else:
            assert (told, desk.paid(booking)) == (300, 300)


def test_avail_16_a_payment_locks_only_its_booking_and_reads_the_clock_after_it(
    desk, booking, monkeypatch
):
    """The one order of locks (ADR-0021): each of these takes one, so two never wait for each
    other."""
    (wrong,), _now = desk.pay(booking, cash(5))
    acts = {
        "pay": lambda: desk.pay(booking, cash(5), now=None),
        "correct": lambda: desk.correct(wrong, cash(6), now=None),
    }
    for name, act in acts.items():
        with CaptureQueriesContext(connection) as queries:
            read_after = []

            def clock(queries=queries, read_after=read_after):
                read_after.append(tables_locked(queries.captured_queries))
                return NOW

            monkeypatch.setattr(timezone, "now", clock)
            act()
            monkeypatch.undo()

            assert tables_locked(queries.captured_queries) == ["bookings_booking"], name
        assert read_after, name
        assert set(map(tuple, read_after)) == {("bookings_booking",)}, name
