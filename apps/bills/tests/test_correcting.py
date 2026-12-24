"""A wrong payment is marked, and the right one stands beside it (docs/rules/bills.md, BILL-19).

It is Saturday 12 December 2026, 10 in the morning. The booking of these tests has a rent of 10,000.
"""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404

from apps.bills.models import CORRECTION, TAKEN_OFF, Kind, Payment, Way, WhyCorrected
from apps.bills.tests.conftest import Desk, cash, cheque, upi
from apps.bills.tests.factories import PaymentFactory
from apps.bookings.tests.conftest import at, on

pytestmark = pytest.mark.django_db


@pytest.fixture
def wrong(desk, booking):
    """5,000 in cash that was typed yesterday."""
    (payment,), _now = desk.pay(booking, cash(5000), day=11, now=at(11, 17))
    return payment


def test_bill_19_the_wrong_one_stays_with_who_when_and_why_and_the_right_one_counts(
    desk, booking, wrong
):
    (right,), corrected_now = desk.correct(
        wrong, cash(500), day=11, note="  One 0  too many ", now=at(12, 11)
    )

    assert corrected_now
    kept, new = desk.payments(booking)
    assert (kept, new) == (wrong, right)
    # What it said is still there.
    assert (kept.amount, kept.way, kept.paid_on) == (5000, Way.CASH, on(11))
    assert (kept.made_by, kept.made_at) == (desk.person, at(11, 17))
    assert (kept.corrected_by, kept.corrected_at) == (desk.person, at(12, 11))
    assert (kept.corrected_why, kept.corrected_note) == (WhyCorrected.AMOUNT, "One 0 too many")
    assert (new.amount, new.made_at, new.corrected_at) == (500, at(12, 11), None)
    # The right one knows which save corrected the wrong one.
    assert new.send_key == kept.corrected_key
    assert desk.paid(booking) == 500


@pytest.mark.parametrize("why", TAKEN_OFF)
def test_bill_19_a_cheque_that_came_back_is_owed_again(desk, booking, why):
    (payment,), _now = desk.pay(booking, cheque(4000, "000123"))
    desk.pay(booking, cash(1000))

    assert desk.correct(payment, why=why) == ([], True)

    assert desk.paid(booking) == 1000
    assert desk.money(booking).so_far.to_pay == 9000
    assert [row.corrected_why for row in desk.payments(booking)] == [why, ""]


def test_bill_15_and_19_one_part_of_a_mixed_payment_is_corrected_alone(desk, booking):
    (notes, phone), _now = desk.pay(booking, cash(2000), upi(3000))

    desk.correct(phone, upi(3500))

    assert desk.paid(booking) == 5500
    counted = Payment.objects.for_business(desk.business).for_branch(desk.branch).counted()
    assert notes in counted
    assert phone not in counted


def test_bill_19_the_right_one_can_be_in_two_ways_or_on_another_day(desk, booking, wrong):
    desk.correct(wrong, cash(2000), upi(3000), why="way", day=10)

    _kept, *right = desk.payments(booking)
    assert [(row.way, row.amount, row.paid_on) for row in right] == [
        (Way.CASH, 2000, on(10)),
        (Way.UPI, 3000, on(10)),
    ]
    assert desk.paid(booking) == 5000


def test_bill_19_a_right_one_that_was_wrong_too_is_corrected_again(desk, booking, wrong):
    (second,), _now = desk.correct(wrong, cash(500), now=at(12, 11))
    # Another payment comes between the two.
    (other,), _now = desk.pay(booking, upi(70), now=at(12, 12))
    (third,), _now = desk.correct(second, cash(50), now=at(12, 13))

    money = desk.money(booking)

    # Each right one stands after what it corrected, and only the last one counts.
    assert money.every == [wrong, second, third, other]
    assert money.corrected_count == 2
    assert [row.payment for row in money.rows] == [third, other]
    assert money.so_far.paid == 120


def test_bill_19_what_changes_nothing_is_refused(desk, booking, wrong):
    with pytest.raises(ValidationError, match="saved already"):
        desk.correct(wrong, cash(5000), day=11)

    assert desk.paid(booking) == 5000
    # Another day alone is a change.
    desk.correct(wrong, cash(5000), day=10, why="date")
    assert desk.money(booking).rows[0].payment.paid_on == on(10)


def test_bill_16_the_right_day_is_never_in_the_future(desk, booking, wrong):
    with pytest.raises(ValidationError):
        desk.correct(wrong, cash(5000), day=13)

    assert [row.corrected_at for row in desk.payments(booking)] == [None]


def test_bill_19_a_reason_comes_from_the_list(desk, booking, wrong):
    with pytest.raises(ValidationError) as refused:
        desk.correct(wrong, cash(1), why="no reason of ours")

    assert "corrected_why" in refused.value.message_dict
    assert desk.paid(booking) == 5000


def test_a_reason_and_its_right_payment_always_fit(desk, wrong):
    with pytest.raises(ValueError, match="needs a right payment"):
        desk.correct(wrong, why="amount")
    with pytest.raises(ValueError, match="has no right payment"):
        desk.correct(wrong, cash(5), why="cheque_back")


def test_bill_20_a_correction_sent_twice_corrects_once(desk, booking, wrong):
    for payment, parts, why in (
        (wrong, [cash(500)], "amount"),
        (desk.pay(booking, upi(9))[0][0], [], "typed_twice"),
    ):
        key = uuid.uuid7()
        right, corrected_now = desk.correct(payment, *parts, why=why, key=key)

        assert desk.correct(payment, *parts, why=why, key=key) == (right, False)
        assert corrected_now
    assert desk.paid(booking) == 500


def test_bill_19_one_that_somebody_corrected_already_is_refused_with_who(desk, booking, wrong):
    desk.correct(wrong, cash(500), now=at(12, 11))

    with pytest.raises(ValidationError) as refused:
        desk.correct(wrong, cash(700))

    (said,) = refused.value.messages
    assert said == (
        f"{desk.person.shown_name()} corrected this payment already, on 12 Dec 2026, 11:00 AM."
    )
    assert desk.paid(booking) == 500


def test_bill_19_a_payment_on_a_cancelled_booking_can_be_corrected(desk, booking, wrong):
    desk.cancel(booking)

    desk.correct(wrong, cash(500), day=11)

    assert desk.paid(booking) == 500


def test_a_payment_of_another_business_and_a_used_key_are_not_found(desk, booking, wrong):
    elsewhere, key = Desk(), uuid.uuid7()
    desk.pay(booking, upi(10), key=key)

    with pytest.raises(Http404):
        elsewhere.correct(wrong, cash(1))
    with pytest.raises(Http404):
        desk.correct(wrong, cash(1), key=key)
    assert desk.paid(booking) == 5010


def test_a_key_that_took_a_payment_off_is_used_up_too(desk, booking):
    """Nothing was saved under it, and still a right payment under it would stand beside both."""
    (notes, phone), _now = desk.pay(booking, cash(100), upi(200))
    key = uuid.uuid7()
    desk.correct(notes, why="typed_twice", key=key)

    for again in (
        lambda: desk.correct(phone, upi(300), key=key),
        lambda: desk.correct(phone, why="typed_twice", key=key),
        lambda: desk.pay(booking, upi(300), key=key),
    ):
        with pytest.raises(Http404):
            again()
    assert desk.paid(booking) == desk.money(booking).so_far.paid == 200
    assert desk.money(booking).every == [notes, phone]


def test_bill_19_the_mark_of_a_correction_is_written_once(desk, booking, wrong):
    desk.correct(wrong, cash(500))
    rows = Payment.objects.for_business(desk.business).for_branch(desk.branch)
    # `wrong` was read before it was corrected, so it still holds no mark.
    unmarked = {column: getattr(wrong, column) for column in CORRECTION}

    for change in (
        lambda: wrong.save(update_fields=CORRECTION),
        lambda: rows.update(**unmarked),
    ):
        with pytest.raises(TypeError, match="corrected once"), transaction.atomic():
            change()
    assert desk.paid(booking) == 500


def test_only_money_received_is_corrected_here(desk, booking):
    """The other kinds get their correction with the services that write them (BILL-26)."""
    kept = PaymentFactory(
        branch=desk.branch, booking=booking, kind=Kind.KEPT, way="", amount=Decimal(5)
    )

    with pytest.raises(Http404):
        desk.correct(kept, why="typed_twice")
