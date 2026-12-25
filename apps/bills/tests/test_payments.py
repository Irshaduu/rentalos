"""Money received for a booking (docs/rules/bills.md, Payments).

It is Saturday 12 December 2026, 10 in the morning. The booking of these tests has a rent of 10,000.
"""

import uuid
from datetime import UTC, date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.bills.models import Kind, Payment, Way
from apps.bills.selectors import money_so_far, paid_on_each
from apps.bills.services import Part, add_payment
from apps.bills.tests.conftest import Desk, cash, cheque, upi
from apps.bills.tests.factories import PaymentFactory
from apps.bookings.models import Status
from apps.bookings.paid import paid_so_far
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to

pytestmark = pytest.mark.django_db


def test_bill_14_a_payment_keeps_how_much_when_how_and_who_typed_it(desk, booking):
    (payment,), saved_now = desk.pay(booking, cheque("2950.50", "  No 000123 "), day=10)

    assert saved_now
    payment.refresh_from_db()
    assert (payment.kind, payment.way, payment.amount) == (
        Kind.RECEIVED,
        Way.CHEQUE,
        Decimal("2950.50"),
    )
    assert (payment.paid_on, payment.reference) == (on(10), "No 000123")
    assert (payment.made_by, payment.made_at) == (desk.person, NOW)


@pytest.mark.parametrize("status", [None, *Status])
def test_bill_14_a_payment_comes_at_any_status_but_cancelled(desk, status):
    dish = desk.item(100, rent=Decimal("250.00"))
    # None is a booking just made, an estimate is one that nobody booked.
    booking = desk.make({dish: 1}, booked=status != Status.ESTIMATE)
    if status in (Status.OUT, Status.BACK, Status.BILLED):
        move_to(booking, status, NOW)
    elif status == Status.CANCELLED:
        desk.cancel(booking)
        with pytest.raises(ValidationError, match="cancelled"):
            desk.pay(booking, cash(100))
        assert desk.payments(booking) == []
        return

    desk.pay(booking, cash(100))

    assert desk.paid(booking) == 100


def test_bill_15_a_payment_in_two_ways_is_one_row_for_each_in_one_save(desk, booking):
    rows, _saved_now = desk.pay(booking, cash(2000), upi(3000, "A1"))

    assert [(row.way, row.amount, row.reference) for row in desk.payments(booking)] == [
        (Way.CASH, 2000, ""),
        (Way.UPI, 3000, "A1"),
    ]
    assert len({(row.send_key, row.paid_on, row.made_at) for row in rows}) == 1
    assert desk.paid(booking) == 5000


def test_bill_15_when_one_way_is_refused_neither_is_saved(desk, booking):
    with pytest.raises(ValidationError):
        desk.pay(booking, cash(2000), upi(0))

    assert desk.payments(booking) == []


@pytest.mark.parametrize("amount", ["0", "-5"])
def test_bill_1_an_amount_of_nothing_or_less_is_refused(desk, booking, amount):
    with pytest.raises(ValidationError):
        desk.pay(booking, cash(amount))


def test_bill_1_a_third_decimal_is_refused_and_never_rounded(desk, booking):
    with pytest.raises(ValidationError):
        desk.pay(booking, cash("100.005"))

    assert desk.payments(booking) == []


def test_bill_16_the_day_is_never_in_the_future(desk, booking):
    with pytest.raises(ValidationError) as refused:
        desk.pay(booking, cash(100), day=13)

    assert list(refused.value.message_dict) == ["paid_on"]
    # Half past midnight is a new day in India, and still the day before on the clock of the server.
    desk.pay(booking, cash(100), day=13, now=at(13, 0, 30).astimezone(UTC))
    assert desk.paid(booking) == 100


def test_bill_16_a_year_typed_short_is_refused(desk, booking):
    with pytest.raises(ValidationError) as refused:
        desk.pay(booking, cash(100), day=-730000)

    assert "Check the year" in str(refused.value)


def test_bill_16_the_year_2000_is_the_first_one(desk, booking):
    def pay_on(day):
        asked = (*desk.place, booking.pk, uuid.uuid7(), desk.person)
        return add_payment(*asked, parts=[cash(5)], paid_on=day, now=NOW)

    with pytest.raises(ValidationError, match="Check the year"):
        pay_on(date(1999, 12, 31))
    pay_on(date(2000, 1, 1))

    assert desk.paid(booking) == 5


# What was paid so far


def test_bill_2_and_17_what_was_paid_is_added_up_from_its_rows(desk, booking):
    desk.pay(booking, cash("1000.50"))
    desk.pay(booking, upi("2000.25"), cash(500))

    so_far = money_so_far(*desk.place, booking)

    assert (so_far.sums.rent, so_far.paid) == (10000, Decimal("3500.75"))
    assert (so_far.to_pay, so_far.above) == (Decimal("6499.25"), 0)


def test_bill_18_before_the_bill_any_amount_is_taken(desk, booking):
    desk.pay(booking, cash(12000))

    so_far = money_so_far(*desk.place, booking)

    assert (so_far.to_pay, so_far.above) == (0, 2000)


def test_bill_17_and_23_each_kind_adds_or_takes_and_every_place_says_the_same(desk, booking):
    """Every kind stands in one sum. The services of the last four come later."""
    desk.pay(booking, cash(5000))
    ways = {Kind.GIVEN_BACK: 1000, Kind.KEPT: 700, Kind.MOVED_OUT: 300, Kind.MOVED_IN: 50}
    for kind, amount in ways.items():
        PaymentFactory(
            branch=desk.branch,
            booking=booking,
            kind=kind,
            way=Way.CASH if kind == Kind.GIVEN_BACK else "",
            amount=Decimal(amount),
        )

    expected = 5000 - 1000 - 700 - 300 + 50
    assert desk.paid(booking) == expected
    assert money_so_far(*desk.place, booking).paid == expected
    assert desk.money(booking).so_far.paid == expected


def test_the_money_of_many_bookings_is_read_with_one_query_and_only_ours(
    desk, booking, django_assert_num_queries
):
    other = desk.make({desk.item(5): 1})
    elsewhere = Desk()
    theirs = elsewhere.make({elsewhere.item(5): 1})
    desk.pay(booking, cash(100))
    desk.pay(other, cash(30), upi(40))
    elsewhere.pay(theirs, cash(999))

    with django_assert_num_queries(1):
        assert paid_on_each(*desk.place, [booking, other, theirs]) == {
            booking.pk: 100,
            other.pk: 70,
        }


def test_adr_0021_the_bookings_read_what_was_paid_through_their_list_of_sources(desk, booking):
    nothing_paid = desk.make({desk.item(5): 1})
    desk.pay(booking, cash(100))

    assert paid_so_far(*desk.place, [booking, nothing_paid]) == {
        booking.pk: 100,
        nothing_paid.pk: 0,
    }


def test_the_rows_of_the_card_add_up_to_its_sum_also_when_the_booking_is_cancelled(desk, booking):
    desk.pay(booking, cash(5000))
    PaymentFactory(branch=desk.branch, booking=booking, kind=Kind.GIVEN_BACK, amount=Decimal(1000))

    def added_up():
        money = desk.money(desk.saved(booking))
        rows = [-row.payment.amount if row.with_minus else row.payment.amount for row in money.rows]
        return money.came_to_nothing, sum(rows)

    # From the rent of 10,000 to the 6,000 still to pay.
    assert added_up() == (False, -4000)
    desk.cancel(booking)
    assert added_up() == (True, 4000)


# Sent twice


def test_bill_20_a_payment_sent_twice_is_saved_once_in_one_way_or_in_two(desk, booking):
    for parts in ([cash(2000)], [cash(2000), upi(3000)]):
        key = uuid.uuid7()
        first, saved_now = desk.pay(booking, *parts, key=key)

        again, saved_again = desk.pay(booking, *parts, key=key)

        assert (saved_now, saved_again) == (True, False)
        assert again == first
    assert desk.paid(booking) == 7000


def test_bill_20_a_repeat_with_other_figures_keeps_the_first(desk, booking):
    key = uuid.uuid7()
    desk.pay(booking, cash(2000), key=key)

    # Also in a way that the first one did not have.
    again, saved_now = desk.pay(booking, upi(9000), key=key)

    assert not saved_now
    assert [(row.way, row.amount) for row in again] == [(Way.CASH, 2000)]
    assert desk.paid(booking) == 2000


def test_bill_20_a_repeat_is_known_also_after_the_booking_was_cancelled(desk, booking):
    key = uuid.uuid7()
    first, _now = desk.pay(booking, cash(2000), key=key)
    desk.cancel(booking)

    assert desk.pay(booking, cash(2000), key=key) == (first, False)


def test_a_key_of_another_booking_or_no_key_of_ours_is_not_found(desk, booking):
    other, key = desk.make({desk.item(5): 1}), uuid.uuid7()
    desk.pay(booking, cash(2000), key=key)

    for wrong in (key, uuid.uuid4()):
        with pytest.raises(Http404):
            desk.pay(other, upi(2000), key=wrong)
    assert desk.payments(other) == []


def test_bus_5_a_booking_of_another_business_takes_no_payment_of_ours(desk):
    elsewhere = Desk()
    theirs = elsewhere.make({elsewhere.item(5): 1})

    with pytest.raises(Http404):
        desk.pay(theirs, cash(100))


# PostgreSQL holds it too


def saved_with(desk, booking, **values):
    PaymentFactory(branch=desk.branch, booking=booking, **values)


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({"way": ""}, id="money received with no way"),
        pytest.param({"kind": Kind.KEPT}, id="money kept with a way"),
        pytest.param({"kind": "lent"}, id="a kind that is not there"),
        pytest.param({"way": "gold"}, id="a way that is not there"),
        pytest.param({"corrected_at": NOW}, id="corrected by nobody"),
        pytest.param({"corrected_note": "Why?"}, id="a note on one that counts"),
    ],
)
def test_the_database_refuses_a_row_that_says_two_things(desk, booking, values):
    with pytest.raises(IntegrityError), transaction.atomic():
        saved_with(desk, booking, **values)


def test_bill_20_the_database_refuses_one_way_twice_under_one_key(desk, booking):
    key = uuid.uuid7()
    saved_with(desk, booking, send_key=key)

    with pytest.raises(IntegrityError), transaction.atomic():
        saved_with(desk, booking, send_key=key)


def test_bus_4_the_database_refuses_a_payment_in_another_branch_than_its_booking(desk, booking):
    elsewhere = Desk()

    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentFactory(branch=elsewhere.branch, booking=booking)
        connection.check_constraints()


def test_bill_19_a_saved_payment_is_never_changed_in_place(desk, booking):
    (payment,), _now = desk.pay(booking, cash(100))
    payment.amount = Decimal(900)
    rows = Payment.objects.for_business(desk.business).for_branch(desk.branch)

    for change in (
        payment.save,
        lambda: payment.save(update_fields=["amount"]),
        lambda: payment.save(update_fields=["corrected_note", "paid_on"]),
        lambda: payment.save(force_update=True),
        lambda: rows.update(amount=900),
        lambda: rows.bulk_update([payment], ["amount"]),
        lambda: rows.bulk_create(
            [payment], update_conflicts=True, unique_fields=["id"], update_fields=["amount"]
        ),
        payment.delete,
        rows.delete,
    ):
        with pytest.raises(TypeError), transaction.atomic():
            change()
    assert desk.paid(booking) == 100


def test_a_payment_says_itself_in_words():
    assert str(Payment(kind=Kind.RECEIVED, way=Way.CASH, amount=Decimal("150000.00"))) == (
        "Cash ₹1,50,000"
    )
    assert Part(Way.CASH, Decimal(1)).reference == ""
