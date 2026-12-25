"""Money that waits: paid on a cancelled booking, or above a final bill (docs/rules/bills.md,
BILL-21 to BILL-23, BILL-26, BILL-27). It is given back, kept or moved, and each can be corrected.

It is Saturday 12 December 2026, 10 in the morning. The booking of these tests has a rent of 10,000.
"""

import random
import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.http import Http404

from apps.bills.models import WHY_WRONG, Kind, Way, WhyCorrected
from apps.bills.selectors import (
    bookings_that_take_money,
    can_be_kept,
    money_so_far,
    money_to_give_back,
)
from apps.bills.tests.conftest import Desk, cash, upi
from apps.bookings.models import Status
from apps.bookings.tests.conftest import NOW, at, on
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def cancelled(desk, booking):
    """The booking, paid 5,000 on and then cancelled."""
    desk.pay(booking, cash(2000), upi(3000), day=5)
    desk.cancel(booking)
    return desk.saved(booking)


@pytest.fixture
def dish(till):
    return till.item(1000, name="Chafing dish", rent=Decimal(250))


@pytest.fixture
def paid_above(till, dish):
    """A booking that was paid 1,500 before its final bill of 1,000."""
    booking = till.back({dish: 4})
    till.pay(booking, upi(1500))
    till.bill(booking)
    return till.saved(booking)


def rows(desk, booking):
    """Every row of this booking: its kind, its amount, and whether it counts."""
    return [(one.kind, one.amount, not one.corrected_at) for one in desk.payments(booking)]


def said_by(refused):
    return " ".join(refused.value.messages)


# ---------------------------------------------------------------------------
# What waits, and where


def test_bill_22_money_on_a_cancelled_booking_waits_until_all_of_it_is_gone(desk, cancelled):
    assert desk.waits(cancelled) == 5000

    desk.money_back(cancelled, cash(1000))
    assert desk.waits(cancelled) == 4000
    desk.keep(cancelled, 1500)
    assert desk.waits(cancelled) == 2500
    other = desk.booked({desk.item(5): 1})
    desk.move(cancelled, other, 2500)

    assert desk.waits(cancelled) == 0
    assert money_to_give_back(*desk.place, NOW) == []
    # Its money adds up to 0 like any other (BILL-23), and what was moved is on the other one.
    assert desk.paid(cancelled) == 0
    assert desk.paid(other) == 2500


def test_bill_21_what_was_paid_above_the_final_bill_waits_and_the_booking_is_paid(till, paid_above):
    assert till.balance(paid_above) == -500
    assert till.waits(paid_above) == 500
    (one,) = money_to_give_back(*till.place, NOW)
    assert (one.booking, one.amount, one.why) == (paid_above, 500, "Paid too much")

    till.money_back(paid_above, upi(500))

    assert (till.balance(paid_above), till.waits(paid_above)) == (0, 0)
    assert money_to_give_back(*till.place, NOW) == []


def test_bill_21_nothing_waits_before_the_final_bill(desk, booking):
    desk.pay(booking, cash(12000))

    assert desk.waits(booking) == 0
    assert money_to_give_back(*desk.place, NOW) == []
    for act in (
        lambda: desk.money_back(booking, cash(1)),
        lambda: desk.move(booking, desk.booked({desk.item(5): 1}), 1),
    ):
        with pytest.raises(ValidationError, match="Nothing waits"):
            act()


def test_bill_22_money_on_an_estimate_waits_from_the_day_after_its_event_began(till, dish):
    """Nobody can book it any more (FOLLOW-5), so its money would be forgotten. The day of the event
    itself it can still be booked."""
    estimate = till.make({dish: 2}, day=18)
    till.pay(estimate, cash(300))
    moved_from = till.booked({dish: 1})
    till.pay(moved_from, cash(5000))
    till.cancel(moved_from)
    till.move(moved_from, estimate, 5000)

    assert till.waits(estimate, now=at(18, 23, 59)) == 0
    assert money_to_give_back(*till.place, at(18, 23, 59)) == []

    later = at(19, 0)
    assert till.waits(estimate, now=later) == 5300
    (one,) = money_to_give_back(*till.place, later)
    assert (one.booking, one.amount, one.why) == (estimate, 5300, "Date passed")
    # Not one with no money, nor a booking whose event is over.
    till.make({dish: 1}, day=13)
    till.pay(till.booked({dish: 1}, day=13), cash(80))
    assert [one.booking for one in money_to_give_back(*till.place, later)] == [estimate]

    other = till.booked({dish: 1}, day=25)
    till.money_back(estimate, upi(1300), now=later)
    till.move(estimate, other, 4000, now=later)
    assert (till.waits(estimate, now=later), till.paid(other)) == (0, 4000)
    assert money_to_give_back(*till.place, later) == []


def test_bill_22_an_estimate_that_gets_a_later_day_can_be_booked_so_its_money_waits_no_more(
    till, dish
):
    estimate = till.make({dish: 2}, day=11, now=at(9, 9))
    till.pay(estimate, cash(300))
    assert till.waits(estimate) == 300

    till.change(estimate, changes={"first_day": on(20), "last_day": on(20)})

    assert till.waits(estimate) == 0
    assert money_to_give_back(*till.place, NOW) == []


def test_bill_22_and_23_money_is_kept_only_on_what_can_never_be_booked_again(till, dish):
    """An estimate could still get a later day and be booked. What was kept would then be asked for
    twice, and the bill of an event that took place would say Cancellation charge."""
    estimate = till.make({dish: 2}, day=11, now=at(9, 9))
    till.pay(estimate, cash(500))
    with pytest.raises(ValidationError, match="Only money of a cancelled booking"):
        till.keep(estimate, 500)
    assert till.waits(estimate) == 500

    till.cancel(estimate)
    till.keep(estimate, 500)

    assert till.waits(estimate) == 0
    with pytest.raises(ValidationError):
        till.change(estimate, changes={"first_day": on(20), "last_day": on(20)})
    with pytest.raises(ValidationError):
        till.book(estimate)
    assert till.saved(estimate).status == Status.CANCELLED


def test_bill_22_and_24_both_kinds_stand_in_one_list_the_oldest_event_first(till, dish):
    later = till.booked({dish: 1}, day=25)
    till.pay(later, cash(700))
    till.cancel(later)
    billed = till.back({dish: 4}, day=14)
    till.pay(billed, cash(1100))
    till.bill(billed)
    # None of these waits: one with nothing paid, one paid in full, one whose payment was wrong, and
    # one of another branch.
    till.cancel(till.booked({dish: 1}))
    in_full = till.back({dish: 4})
    till.bill(in_full)
    till.pay(in_full, cash(1000))
    wrong = till.booked({dish: 1})
    (payment,), _now = till.pay(wrong, cash(300))
    till.cancel(wrong)
    till.correct(payment, why="typed_twice")
    elsewhere = Desk(branch=BranchFactory(business=till.business))
    theirs = elsewhere.booked({elsewhere.item(5): 1})
    elsewhere.pay(theirs, cash(90))
    elsewhere.cancel(theirs)

    waiting = money_to_give_back(*till.place, NOW)

    assert [(one.booking, one.amount) for one in waiting] == [(billed, 100), (later, 700)]
    assert [(one.amount) for one in money_to_give_back(*elsewhere.place, NOW)] == [90]
    assert [one.amount for one in waiting] == [till.waits(one.booking) for one in waiting]


# ---------------------------------------------------------------------------
# Give back, keep, move


def test_bill_22_money_given_back_is_a_row_with_its_way_and_its_day(desk, cancelled):
    (row,), saved_now = desk.money_back(cancelled, upi(1200, "  A 1 "), day=11)

    assert saved_now
    assert (row.kind, row.way, row.amount) == (Kind.GIVEN_BACK, Way.UPI, 1200)
    assert (row.reference, row.paid_on) == ("A 1", on(11))
    assert (row.made_by, row.made_at) == (desk.person, NOW)


def test_bill_23_money_kept_is_a_cancellation_charge_and_no_money_received(desk, cancelled):
    (row,), _now = desk.keep(cancelled, 5000)

    assert (row.kind, row.way, row.paid_on) == (Kind.KEPT, "", on(12))
    assert row.kind_in_words == "Cancellation charge"
    assert desk.paid(cancelled) == 0


def test_bill_21_money_above_a_final_bill_is_never_kept(till, paid_above, desk, cancelled):
    assert can_be_kept(cancelled)
    assert not can_be_kept(paid_above)
    with pytest.raises(ValidationError, match="Only money of a cancelled booking"):
        till.keep(paid_above, 100)
    assert till.waits(paid_above) == 500


def test_bill_23_money_moved_is_two_rows_saved_together(desk, cancelled):
    other = desk.booked({desk.item(5): 1})

    (left,), _now = desk.move(cancelled, other, 2000)

    (arrived,) = desk.payments(other)
    assert (left.kind, arrived.kind) == (Kind.MOVED_OUT, Kind.MOVED_IN)
    for one in (left, arrived):
        assert (one.amount, one.way, one.paid_on, one.made_at) == (2000, "", on(12), NOW)
    assert left.send_key == arrived.send_key
    # The customer's money is the same as before.
    assert desk.paid(cancelled) + desk.paid(other) == 5000
    # Each page names the other booking.
    assert desk.money(cancelled).every[-1].kind_in_words == f"Moved to booking {other.number}"
    assert desk.money(other).every[0].kind_in_words == f"Moved from booking {cancelled.number}"


@pytest.mark.parametrize("amount", ["5000.01", "6000"])
def test_bill_22_never_more_than_what_waits(desk, cancelled, amount):
    other = desk.booked({desk.item(5): 1})
    for act in (
        lambda: desk.money_back(cancelled, cash(amount)),
        lambda: desk.keep(cancelled, amount),
        lambda: desk.move(cancelled, other, amount),
    ):
        with pytest.raises(ValidationError) as refused:
            act()
        assert refused.value.message_dict == {
            "amount": ["Only ₹5,000 waits, so it cannot be more."]
        }
    assert desk.waits(cancelled) == 5000
    assert desk.payments(other) == []


@pytest.mark.parametrize("amount", ["0", "-5"])
def test_bill_1_the_amount_is_above_zero(desk, cancelled, amount):
    for act in (
        lambda: desk.money_back(cancelled, cash(amount)),
        lambda: desk.keep(cancelled, amount),
    ):
        with pytest.raises(ValidationError):
            act()
    assert desk.waits(cancelled) == 5000


def test_bill_16_the_day_it_was_given_back_is_never_in_the_future(desk, cancelled):
    with pytest.raises(ValidationError) as refused:
        desk.money_back(cancelled, cash(5), day=13)

    assert "paid_on" in refused.value.message_dict


def test_bill_22_money_moves_only_to_another_booking_of_the_same_customer(desk, cancelled):
    theirs = desk.booked(
        {desk.item(5): 1}, customer=CustomerFactory(business=desk.business, name="Lotus")
    )
    called_off = desk.booked({desk.item(5): 1})
    desk.cancel(called_off)

    with pytest.raises(ValidationError, match="same customer"):
        desk.move(cancelled, theirs, 100)
    with pytest.raises(ValidationError, match="is cancelled"):
        desk.move(cancelled, called_off, 100)
    with pytest.raises(ValueError, match="another booking"):
        desk.move(cancelled, cancelled, 100)
    elsewhere = Desk()
    with pytest.raises(Http404):
        desk.move(cancelled, elsewhere.booked({elsewhere.item(5): 1}), 100)
    assert desk.waits(cancelled) == 5000


def test_bill_18_and_22_a_billed_booking_takes_no_more_than_its_balance(till, dish):
    booking = till.booked({dish: 40})
    till.pay(booking, cash(5000))
    till.cancel(booking)
    billed = till.back({dish: 4})
    till.bill(billed)

    with pytest.raises(ValidationError) as refused:
        till.move(booking, billed, 1001)
    assert said_by(refused) == f"Booking {billed.number} takes at most ₹1,000, its balance."
    till.move(booking, billed, 1000)
    with pytest.raises(ValidationError) as refused:
        till.move(booking, billed, 1)

    assert said_by(refused) == f"Booking {billed.number} is paid, so it takes no money."
    assert (till.balance(billed), till.waits(booking)) == (0, 4000)


def test_bill_22_what_the_page_offers_to_move_to_is_what_the_save_takes(till, dish, desk):
    booking = till.booked({dish: 1}, day=20)
    till.pay(booking, cash(50))
    till.cancel(booking)
    estimate = till.make({dish: 1}, day=13)
    passed = till.make({dish: 1}, day=11, now=at(9, 9))
    booked = till.booked({dish: 1}, day=24)
    billed = till.back({dish: 4}, day=14)
    till.bill(billed)
    till.pay(billed, cash(400))
    paid = till.back({dish: 4}, day=15)
    till.bill(paid)
    till.pay(paid, cash(1000))
    called_off = till.booked({dish: 1}, day=16)
    till.cancel(called_off)
    till.booked({dish: 1}, customer=CustomerFactory(business=till.business))

    offered = bookings_that_take_money(*till.place, booking, NOW)

    assert [(one.booking, one.balance) for one in offered] == [
        (estimate, None),
        (billed, 600),
        (booked, None),
    ]
    assert passed not in [one.booking for one in offered]
    for one in offered:
        till.move(booking, one.booking, 1)
    for refused in (paid, called_off):
        with pytest.raises(ValidationError):
            till.move(booking, refused, 1)


def test_bill_20_the_same_send_twice_is_saved_once(desk, cancelled):
    other = desk.booked({desk.item(5): 1})
    acts = (
        lambda key: desk.money_back(cancelled, cash(100), key=key),
        lambda key: desk.keep(cancelled, 100, key=key),
        lambda key: desk.move(cancelled, other, 100, key=key),
    )
    for act in acts:
        key = uuid.uuid7()
        saved, saved_now = act(key)

        assert act(key) == (saved, False)
        assert saved_now
    assert desk.waits(cancelled) == 4700
    assert desk.paid(other) == 100


def test_a_used_key_and_a_booking_of_another_business_are_not_found(desk, cancelled):
    elsewhere, key = Desk(), uuid.uuid7()
    other = desk.booked({desk.item(5): 1})
    desk.pay(other, cash(5), key=key)

    with pytest.raises(Http404):
        desk.money_back(cancelled, cash(5), key=key)
    with pytest.raises(Http404):
        desk.move(cancelled, desk.booked({desk.item(5): 1}), 5, key=key)
    with pytest.raises(Http404):
        elsewhere.keep(cancelled, 5)
    assert desk.waits(cancelled) == 5000


# ---------------------------------------------------------------------------
# Corrected


@pytest.mark.parametrize("kind", [Kind.GIVEN_BACK, Kind.KEPT])
def test_bill_26_the_wrong_one_is_marked_and_the_money_waits_again(desk, cancelled, kind):
    (row,), _now = (
        desk.money_back(cancelled, cash(900))
        if kind == Kind.GIVEN_BACK
        else desk.keep(cancelled, 900)
    )

    marked, corrected_now = desk.take_back(
        row, why="decided", note=" Asked  again ", now=at(12, 11)
    )

    assert corrected_now
    assert marked == row
    assert (marked.corrected_by, marked.corrected_at) == (desk.person, at(12, 11))
    assert (marked.corrected_why, marked.corrected_note) == (WhyCorrected.DECIDED, "Asked again")
    assert marked.amount == 900
    assert desk.waits(cancelled) == 5000
    # Then it is chosen once more.
    desk.keep(cancelled, 5000)
    assert desk.waits(cancelled) == 0


@pytest.mark.parametrize("side", ["left", "arrived"])
def test_bill_26_both_rows_of_a_move_are_marked_together_from_either_side(desk, cancelled, side):
    other = desk.booked({desk.item(5): 1})
    (left,), _now = desk.move(cancelled, other, 2000)
    (arrived,) = desk.payments(other)
    key = uuid.uuid7()

    desk.take_back(left if side == "left" else arrived, why="other_booking", key=key)

    for row in (desk.payments(cancelled)[-1], desk.payments(other)[-1]):
        assert (row.corrected_key, row.corrected_why) == (key, "other_booking")
    assert (desk.waits(cancelled), desk.paid(other)) == (5000, 0)


def test_bill_26_a_correction_sent_twice_corrects_once_and_a_second_person_hears_who(
    desk, cancelled
):
    (row,), _now = desk.keep(cancelled, 900)
    key = uuid.uuid7()
    marked, _done_now = desk.take_back(row, key=key)

    assert desk.take_back(row, key=key) == (marked, False)
    with pytest.raises(ValidationError) as refused:
        desk.take_back(row)
    assert said_by(refused) == (
        f"{desk.person.shown_name()} corrected this already, on 12 Dec 2026, 10:00 AM."
    )


def test_bill_26_the_reason_fits_the_kind(desk, cancelled):
    """Money that was kept has no way and no cheque, and a payment is never "decided"."""
    (kept,), _now = desk.keep(cancelled, 900)
    (payment, _more) = desk.payments(cancelled)[:2]

    for act in (
        lambda: desk.take_back(kept, why="cheque_back"),
        lambda: desk.take_back(kept, why="no reason of ours"),
        lambda: desk.correct(payment, cash(5), why="decided"),
    ):
        with pytest.raises(ValidationError) as refused:
            act()
        assert "corrected_why" in refused.value.message_dict
    assert WHY_WRONG.keys() == set(Kind)
    assert desk.waits(cancelled) == 4100


def test_bill_26_a_payment_is_not_corrected_here(desk, cancelled):
    """It may need a right one beside it (BILL-19)."""
    with pytest.raises(Http404):
        desk.take_back(desk.payments(cancelled)[0])


def test_bill_27_a_payment_whose_money_left_is_corrected_only_after_that(desk, cancelled):
    notes, phone = desk.payments(cancelled)
    (given,), _now = desk.money_back(cancelled, cash(2500))
    (kept,), _now = desk.keep(cancelled, 1000)

    with pytest.raises(ValidationError) as refused:
        desk.correct(phone, why="cheque_back")
    assert said_by(refused) == (
        f"Some of this money left booking {cancelled.number} already. Correct that first: "
        "Given back 12 Dec, ₹2,500; Cancellation charge 12 Dec, ₹1,000."
    )
    with pytest.raises(ValidationError):
        desk.correct(phone, upi("1499.99"))
    # What is left covers it to the last rupee.
    desk.correct(phone, upi(1500))
    assert desk.waits(cancelled) == 0

    desk.take_back(given)
    desk.take_back(kept)
    desk.correct(notes, why="typed_twice")
    assert desk.waits(cancelled) == 1500


def test_bill_27_a_move_is_not_undone_while_its_money_went_on(desk, cancelled):
    other, third = (desk.booked({desk.item(5): 1}) for _ in range(2))
    (first_move,), _now = desk.move(cancelled, other, 2000)
    desk.cancel(other)
    (second_move,), _now = desk.move(other, third, 1500)

    with pytest.raises(ValidationError) as refused:
        desk.take_back(first_move)
    assert f"left booking {other.number} already" in said_by(refused)
    assert f"Moved to booking {third.number}, 12 Dec, ₹1,500" in said_by(refused)
    assert [one.corrected_at for one in desk.payments(cancelled)] == [None] * 3

    desk.take_back(second_move)
    desk.take_back(first_move)
    assert [desk.paid(one) for one in (cancelled, other, third)] == [5000, 0, 0]


def test_bill_13_and_21_after_a_cancelled_bill_what_was_given_back_still_counts(
    till, paid_above, dish
):
    """Its next final bill then says what is still to pay."""
    till.money_back(paid_above, upi(500))
    till.cancel_bill(till.the_bill(paid_above))
    assert till.waits(paid_above) == 0

    till.bill(paid_above, charges={"transport": 300})

    assert till.balance(paid_above) == 300
    assert money_so_far(*till.place, paid_above).paid == 1000


# ---------------------------------------------------------------------------
# Any mix of them


@pytest.mark.parametrize("seed", range(4))
def test_bill_17_22_and_23_after_any_mix_the_money_of_a_customer_adds_up(till, dish, seed):
    """Whatever happens, no booking has less than nothing, what waits is on the list, and all that
    was received is on a booking, was given back, or was kept."""
    chance = random.Random(seed)  # noqa: S311
    cancelled = [till.booked({dish: 40}) for _ in range(2)]
    billed = till.back({dish: 4})
    still_open = till.booked({dish: 1})
    everything = [*cancelled, billed, still_open]
    till.pay(billed, cash(1400))
    for one in cancelled:
        till.pay(one, cash(chance.randint(1, 900)), upi(chance.randint(1, 900)))
        till.cancel(one)
    till.bill(billed)

    def any_row():
        return chance.choice(
            [row for one in everything for row in till.payments(one) if not row.corrected_at]
        )

    def correct():
        row = any_row()
        if row.kind == Kind.RECEIVED:
            till.correct(row, cash(chance.randint(1, 900)))
        else:
            till.take_back(row)

    done = 0
    for _ in range(40):
        one, amount = chance.choice(everything), chance.randint(1, 500)
        to = chance.choice([other for other in everything if other != one])
        act = chance.choice(
            [
                lambda one=one, amount=amount: till.money_back(one, cash(amount)),
                lambda one=one, amount=amount: till.keep(one, amount),
                lambda one=one, amount=amount, to=to: till.move(one, to, amount),
                correct,
            ]
        )
        try:
            act()
        except ValidationError:
            continue
        done += 1

        sums = dict.fromkeys(Kind, Decimal(0))
        for each in everything:
            for row in till.payments(each):
                sums[row.kind] += 0 if row.corrected_at else row.amount
        assert sums[Kind.MOVED_OUT] == sums[Kind.MOVED_IN]
        on_bookings = [till.paid(each) for each in everything]
        assert min(on_bookings) >= 0
        assert sum(on_bookings) == (sums[Kind.RECEIVED] - sums[Kind.GIVEN_BACK] - sums[Kind.KEPT])
        assert {one.booking.pk: one.amount for one in money_to_give_back(*till.place, NOW)} == {
            each.pk: till.waits(each) for each in everything if till.waits(each)
        }
    assert done > 5
    assert till.saved(billed).status == Status.BILLED
