"""The balance of a final bill, the payments after it, and what every list says of it
(docs/rules/bills.md, BILL-17, BILL-18, BILL-20 and BILL-21; BOOK-2; BORROW-6).

It is Saturday 12 December 2026, 10 in the morning. The booking has a rent of 10,000.
"""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.bills.models import Kind
from apps.bills.selectors import balance_on_each, money_so_far
from apps.bills.tests.conftest import Till, cash, upi
from apps.bills.tests.factories import PaymentFactory
from apps.bookings.balance import balances_of
from apps.bookings.models import Status
from apps.bookings.selectors import (
    booking_list,
    booking_page,
    bookings_of_customer,
    shown_status,
    shown_statuses,
)
from apps.bookings.services import Edit, change_booking
from apps.bookings.tests.conftest import NOW

pytestmark = pytest.mark.django_db

FOUNTAIN = {
    "name": "Fountain",
    "lender": "Lotus Events",
    "pieces": 2,
    "rent": Decimal(900),
    "cost": Decimal(600),
}


@pytest.fixture
def dish(till):
    return till.item(100, name="Chafing dish", rent=Decimal("250.00"))


@pytest.fixture
def booking(till, dish):
    return till.back({dish: 40})


# ---------------------------------------------------------------------------
# What it is


def test_bill_17_it_is_the_bill_less_what_was_paid_plus_what_was_given_back(till, booking):
    till.charge(booking, transport="1500.50")
    till.pay(booking, cash(3000))
    assert till.balance(booking) is None

    till.bill(booking)
    assert till.balance(booking) == Decimal("8500.50")

    till.pay(booking, upi(2000))
    PaymentFactory(
        branch=till.branch, booking=booking, kind=Kind.GIVEN_BACK, amount=Decimal("100.25")
    )
    assert till.balance(booking) == Decimal("6600.75")


def test_bill_17_a_corrected_payment_counts_no_more(till, booking):
    till.bill(booking)
    (payment,), _now = till.pay(booking, cash(10000))
    assert till.balance(booking) == 0

    till.correct(payment, why="cheque_back")

    assert till.balance(booking) == 10000


def test_bill_17_the_balances_of_a_whole_list_take_two_queries_and_are_only_ours(
    till, booking, dish, django_assert_num_queries
):
    till.bill(booking, discount=1)
    others = [till.back({dish: 1}) for _ in range(3)]
    for other in others[:2]:
        till.bill(other)
    till.pay(others[0], cash(50))
    elsewhere = Till()
    theirs = elsewhere.back({elsewhere.item(5): 1})
    elsewhere.bill(theirs)

    with django_assert_num_queries(2):
        found = balance_on_each(*till.place, [booking, *others, theirs])

    assert found == {booking.pk: 9999, others[0].pk: 200, others[1].pk: 250}


def test_adr_0021_the_bookings_read_the_balances_through_their_list_of_sources(
    till, booking, dish, django_assert_num_queries
):
    not_billed = till.back({dish: 1})
    with django_assert_num_queries(0):
        assert balances_of(*till.place, [booking, not_billed]) == {}

    till.bill(booking)

    assert balances_of(*till.place, [till.saved(booking), not_billed]) == {booking.pk: 10000}


# ---------------------------------------------------------------------------
# A payment after the bill


def test_bill_18_a_payment_above_the_balance_is_refused_with_the_balance_named(till, booking):
    till.pay(booking, cash("5500.50"))
    till.bill(booking)

    with pytest.raises(ValidationError) as refused:
        till.pay(booking, cash(4000), upi("499.51"))

    assert refused.value.message_dict == {
        "amount": ["The balance is ₹4,499.50, so it cannot be more."]
    }
    assert till.balance(booking) == Decimal("4499.50")
    till.pay(booking, cash(4000), upi("499.50"))
    assert till.balance(booking) == 0
    with pytest.raises(ValidationError, match="It is paid, so it takes no payment."):
        till.pay(booking, cash(1))


def test_bill_18_before_the_bill_and_after_its_cancel_any_amount_is_taken(till, booking):
    till.pay(booking, cash(9000))
    bill, _now = till.bill(booking)
    till.cancel_bill(bill)

    till.pay(booking, cash(9000))

    assert till.paid(booking) == 18000


def test_bill_18_a_right_payment_is_never_above_what_the_wrong_one_and_the_balance_make(
    till, booking
):
    (wrong,), _now = till.pay(booking, cash(4000))
    till.bill(booking)

    with pytest.raises(ValidationError) as refused:
        till.correct(wrong, cash(10001))
    assert refused.value.message_dict == {
        "amount": ["Without this payment the balance is ₹10,000, so it cannot be more."]
    }

    till.correct(wrong, cash(10000))
    assert till.balance(booking) == 0


def test_bill_19_and_21_the_way_of_a_payment_can_be_put_right_when_there_is_money_to_give_back(
    till, booking
):
    (wrong,), _now = till.pay(booking, cash(12000))
    till.bill(booking)
    assert till.balance(booking) == -2000

    till.correct(wrong, upi(12000), why="way")

    assert till.balance(booking) == -2000
    # Never more than it was.
    (right,) = [one for one in till.payments(booking) if one.corrected_at is None]
    with pytest.raises(ValidationError) as refused:
        till.correct(right, upi(12001))
    assert refused.value.message_dict == {
        "amount": [
            "More was paid than the final bill already, so it can be at most ₹12,000.",
        ]
    }


def test_bill_21_more_paid_than_the_bill_is_paid_and_says_how_much_to_give_back(till, booking):
    till.pay(booking, cash(12000))

    till.bill(booking)

    so_far = money_so_far(*till.place, booking)
    assert (so_far.to_pay, so_far.above, so_far.is_billed) == (0, 2000, True)
    page = booking_page(*till.place, booking.pk, now=NOW, with_money=True)
    assert (page.status.word, page.steps[-1].state) == ("Paid", "now")


def test_bill_18_before_the_bill_what_is_to_pay_is_the_rent_and_the_charges_saved_so_far(
    till, dish
):
    booking = till.booked({dish: 40})
    till.charge(booking, transport=1500)
    till.pay(booking, cash(1000))

    so_far = money_so_far(*till.place, booking)

    assert (so_far.sums.rent, so_far.sums.charges, so_far.to_pay) == (10000, 1500, 10500)


def test_godown_20_what_is_missing_is_in_no_sum_before_the_bill(till, dish):
    """It can still come back."""
    booking = till.back({dish: 40}, {dish.name: (39, 0)})

    assert money_so_far(*till.place, booking).to_pay == 10000


# ---------------------------------------------------------------------------
# The words of a status


def test_book_2_a_billed_booking_is_balance_due_until_it_is_paid(till, booking):
    def said(**who):
        statuses = shown_statuses(*till.place, [till.saved(booking)], NOW, **who)
        return (statuses[booking.pk].word, statuses[booking.pk].tone)

    assert said(with_money=True) == ("Bill to make", "warning")
    till.bill(booking)
    assert said(with_money=True) == ("Balance due", "warning")
    till.pay(booking, cash(10000))
    assert said(with_money=True) == ("Paid", "success")
    # A role that sees no money reads only that it is billed (ROLE-18).
    assert said(with_money=False) == ("Billed", "")


def test_role_18_a_balance_is_never_said_to_a_role_that_sees_no_money(till, booking):
    till.bill(booking)

    status = shown_status(till.saved(booking), NOW, with_money=False, balance=Decimal(5))

    assert status.word == "Billed"
    page = booking_page(*till.place, booking.pk, now=NOW)
    assert (page.status.word, [step.name for step in page.steps][-1]) == ("Billed", "Back")


def test_book_2_the_list_and_the_customers_page_say_the_same_with_the_same_queries(
    till, dish, django_assert_max_num_queries
):
    due, paid = till.back({dish: 1}), till.back({dish: 2})
    for one in (due, paid):
        till.bill(one)
    till.pay(paid, cash(500))
    expected = {due.pk: "Balance due", paid.pk: "Paid"}

    def words(months):
        return {row.booking.pk: row.status.word for month in months for row in month.rows}

    listed = booking_list(*till.place, now=NOW, show="billed", with_money=True)
    theirs = bookings_of_customer(*till.place, till.customer, now=NOW, with_money=True)
    assert words(listed.months) == words(theirs) == expected
    without = booking_list(*till.place, now=NOW, show="billed")
    assert words(without.months) == dict.fromkeys(expected, "Billed")


# ---------------------------------------------------------------------------
# What the borrowed items cost us


def test_borrow_6_the_charges_join_in_what_is_left_and_the_cost_is_on_no_bill(till, dish):
    booking = till.back({dish: 40}, borrowed={uuid.uuid7(): FOUNTAIN})
    till.charge(booking, transport=1500)

    before = till.money(booking).borrowed
    bill, _now = till.bill(booking)
    after = till.money(till.saved(booking)).borrowed

    # A rent of 11,800 and a transport of 1,500, less 2 fountains at 600.
    assert (before.rent, before.charges, before.cost, before.left) == (11800, 1500, 1200, 12100)
    assert after == before
    assert till.total(bill) == 13300
    assert not [line for line in till.lines(bill) if "1200" in str(line) or "600" in str(line)]


def test_borrow_6_and_book_15_the_cost_can_change_after_the_bill_and_the_bill_stays(till, dish):
    booking = till.back({dish: 40}, borrowed={uuid.uuid7(): FOUNTAIN})
    bill, _now = till.bill(booking)
    total = till.total(bill)
    key = till.borrowed(booking, "Fountain").pk

    change = {key: Edit({"cost": Decimal(600)}, {"cost": Decimal(700)})}
    change_booking(*till.place, booking.pk, till.person, borrowed=change, now=NOW)

    assert till.saved(booking).status == Status.BILLED
    assert till.money(till.saved(booking)).borrowed.left == 11800 - 1400
    assert till.total(bill) == total


def test_borrow_6_nothing_borrowed_has_no_such_sum(till, booking):
    assert till.money(booking).borrowed is None
