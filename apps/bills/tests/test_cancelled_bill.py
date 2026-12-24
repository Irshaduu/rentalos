"""A final bill that was cancelled, and what is found after a bill that counts (docs/rules/bills.md,
BILL-13; docs/rules/godown.md, GODOWN-20 to GODOWN-23).

The stock and the open pieces must be the same after every story, so one test makes stories by
chance. It is Saturday 12 December 2026, 10 in the morning.
"""

import random
import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bills.models import RoundTo, WhyBillCancelled
from apps.bills.selectors import cancelled_bills, last_cancelled, saved_charges
from apps.bills.tests.conftest import cash, upi
from apps.bills.tests.factories import FinalBillFactory
from apps.bookings.models import Status, StatusChange
from apps.bookings.selectors import booking_page
from apps.bookings.tests.conftest import NOW, at
from apps.godown import selectors as godown
from apps.godown.models import GoneStep, Step
from apps.godown.selectors import all_gone, gone_of
from apps.godown.services import set_borrowed_price
from apps.stock.models import Item
from apps.stock.selectors import pieces_owned
from apps.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

FOUNTAIN = {"name": "Fountain", "lender": "Lotus Events", "pieces": 2, "rent": Decimal(900)}


@pytest.fixture
def dish(till):
    return till.item(100, name="Chafing dish", rent=Decimal("250.00"))


@pytest.fixture
def booking(till, dish):
    """40 dishes: 3 are missing and 1 is broken."""
    return till.back({dish: 40}, {"Chafing dish": (37, 1)})


@pytest.fixture
def with_a_fountain(till, dish):
    """2 borrowed fountains: one is missing, and what one costs is typed."""
    booking = till.back({dish: 1}, {"Fountain": (1, 0)}, borrowed={uuid.uuid7(): FOUNTAIN})
    price_of_the_fountain(till, booking)
    return booking


def price_of_the_fountain(till, booking):
    fountain = till.borrowed(booking, "Fountain")
    set_borrowed_price(*till.place, fountain.pk, till.person, price=Decimal(9000), now=NOW)


# ---------------------------------------------------------------------------
# The cancel


def test_bill_13_it_is_kept_with_its_number_who_when_and_why(till, booking):
    bill, _now = till.bill(booking, discount=500)
    lines, total = till.lines(bill), till.total(bill)

    cancelled, done_now = till.cancel_bill(bill, why="amount", note="  No  transport ", now=at(13))

    assert done_now
    assert (cancelled.cancelled_by, cancelled.cancelled_at) == (till.person, at(13))
    assert (cancelled.cancelled_why, cancelled.cancelled_note) == ("amount", "No transport")
    assert cancelled.number == "26-27/0001"
    assert (till.lines(cancelled), till.total(cancelled)) == (lines, total)
    assert till.the_bill(booking) is None
    assert cancelled_bills(*till.place, booking) == [cancelled]


def test_bill_13_the_booking_is_back_with_its_pieces_open_and_in_the_count_again(
    till, booking, dish
):
    open_before = till.gone(booking)
    bill, _now = till.bill(booking)

    till.cancel_bill(bill)

    assert till.saved(booking).status == Status.BACK
    assert till.gone(booking) == open_before
    assert till.charged(booking) == {}
    note = f"Booking {booking.number}"
    assert till.counts_of_item(dish)[1:] == [("charged", -4, note), ("bill_cancelled", 4, note)]
    assert till.owned([dish]) == [100]
    till.assert_everything_agrees()


def test_bill_13_its_page_still_says_who_counted_the_load_and_when(till, booking):
    """Not who cancelled the bill: that stands beside the bill."""
    counted = booking_page(*till.place, booking.pk, now=NOW).steps[-1].change
    bill, _now = till.bill(booking)
    till.cancel_bill(bill, now=at(15))

    back = booking_page(*till.place, booking.pk, now=at(15)).steps[-1]

    assert (back.name, back.state) == ("Back", "now")
    assert back.change == counted
    # Both are kept (BOOK-2).
    changes = StatusChange.objects.for_business(till.business).filter(booking=booking)
    assert list(changes.order_by("made_at", "pk").values_list("status", flat=True))[-3:] == [
        "back",
        "billed",
        "back",
    ]


def test_bill_13_its_payments_and_its_charges_stay_and_a_new_bill_takes_the_next_number(
    till, booking
):
    till.charge(booking, transport=1500)
    till.pay(booking, cash(5000))
    bill, _now = till.bill(booking)
    till.pay(booking, upi(1000))

    till.cancel_bill(bill)

    assert till.paid(booking) == 6000
    assert till.balance(booking) is None
    assert saved_charges(*till.place, booking) == {"transport": 1500}
    new, _now = till.bill(booking, discount=100)
    assert new.number == "26-27/0002"
    assert till.balance(booking) == 10000 + 1500 + 4 * 3200 - 100 - 6000


def test_bill_13_everything_can_be_put_right_after_it(till, booking, dish):
    """A missing piece that came back, and the whole count again."""
    bill, _now = till.bill(booking)
    till.cancel_bill(bill)

    (step,), _now = till.came_back(booking, dish.name, whole=1)
    till.undo_came_back(step)
    till.counted(booking, {dish.name: (39, 0)})
    new, _now = till.bill(booking)

    assert till.total(new) == 10000 + 3200
    assert till.owned([dish]) == [99]
    till.assert_everything_agrees()


def test_bill_13_a_second_tap_changes_nothing(till, booking, dish):
    bill, _now = till.bill(booking)
    till.cancel_bill(bill, why="amount")

    again, done_now = till.cancel_bill(bill, why="count", now=at(14))

    assert not done_now
    assert (again.cancelled_why, again.cancelled_at) == ("amount", NOW)
    assert till.owned([dish]) == [100]


def test_bill_13_a_late_tap_never_cancels_the_bill_made_after_it(till, booking):
    first, _now = till.bill(booking)
    till.cancel_bill(first)
    second, _now = till.bill(booking)

    assert not till.cancel_bill(first)[1]

    assert till.the_bill(booking) == second


def test_bill_13_the_reason_comes_from_the_list(till, booking):
    bill, _now = till.bill(booking)

    with pytest.raises(ValidationError), transaction.atomic():
        till.cancel_bill(bill, why="because")

    assert till.the_bill(booking) == bill
    assert set(WhyBillCancelled.values) == {"amount", "came_back", "count", "too_early"}


def test_bill_13_postgresql_keeps_a_cancel_whole_and_our_code_writes_it_once(till, booking):
    with pytest.raises(IntegrityError, match="cancelled_whole"), transaction.atomic():
        FinalBillFactory(cancelled_at=NOW)
    with pytest.raises(IntegrityError, match="cancelled_whole"), transaction.atomic():
        FinalBillFactory(cancelled_note="Half of it")
    bill, _now = till.bill(booking)
    bill, _done = till.cancel_bill(bill)
    bill.cancelled_at = None

    with pytest.raises(TypeError, match="cancelled once"), transaction.atomic():
        bill.save(update_fields=["cancelled_at"])


def test_bill_13_the_last_one_that_was_cancelled_fills_in_the_next(till, booking):
    assert last_cancelled(*till.place, booking) is None
    first, _now = till.bill(booking, discount=100)
    till.cancel_bill(first)
    second, _now = till.bill(booking, discount=253, round_to=RoundTo.UP, now=at(13))
    till.cancel_bill(second, now=at(13))

    assert last_cancelled(*till.place, booking) == second
    assert cancelled_bills(*till.place, booking) == [second, first]


# ---------------------------------------------------------------------------
# Found after the bill


def test_godown_20_missing_and_broken_stay_open_until_the_bill_and_nothing_changes_after_it(
    till, booking, dish
):
    row = till.missing_row(booking, dish.name)
    till.bill(booking)

    with pytest.raises(ValidationError, match="Billed now"):
        till.came_back(booking, "", whole=1, row=row)
    with pytest.raises(ValidationError, match="Billed now"):
        till.counted(booking)

    assert till.charged(booking) == {(dish.name, "missing"): 3, (dish.name, "broken"): 1}


def test_godown_21_a_charged_piece_that_is_found_is_in_the_stock_again_and_the_charge_stays(
    till, booking, dish
):
    bill, _now = till.bill(booking)
    total = till.total(bill)

    step, saved_now = till.found(booking, dish.name, 2, now=at(14))

    assert saved_now
    assert (step.step, step.pieces, step.made_by, step.made_at) == ("found", 2, till.person, at(14))
    assert till.charged(booking) == {(dish.name, "missing"): 1, (dish.name, "broken"): 1}
    note = f"Booking {booking.number}"
    assert till.counts_of_item(dish)[1:] == [("charged", -4, note), ("came_back", 2, note)]
    assert till.owned([dish]) == [98]
    assert till.total(bill) == total
    assert till.saved(booking).status == Status.BILLED
    till.assert_everything_agrees()


def test_godown_21_never_more_than_were_charged_and_a_broken_one_is_never_found(
    till, booking, dish
):
    till.bill(booking)
    till.found(booking, dish.name, 2)

    with pytest.raises(ValidationError) as refused:
        till.found(booking, dish.name, 2)

    assert refused.value.message_dict == {
        "pieces": ["Only 1 of them were charged and are not found yet."]
    }
    # What came back broken is on a row of its own, and is here already.
    broken = next(one.row for one in gone_of(*till.place, booking).charged if one.kind == "broken")
    row = till.charged_row(booking, dish.name)
    assert row == broken  # The first row of the line stands for both kinds.
    till.found(booking, dish.name, 1)
    with pytest.raises(ValidationError, match="None of these is missing any more."):
        till.found(booking, "", 1, row=row)
    assert till.charged(booking) == {(dish.name, "broken"): 1}


def test_godown_21_only_after_the_final_bill(till, booking, dish):
    row = till.missing_row(booking, dish.name)

    with pytest.raises(ValidationError, match="Mark them as come back"):
        till.found(booking, "", 1, row=row)

    assert till.owned([dish]) == [100]


def test_godown_21_the_same_form_sent_twice_finds_once(till, booking, dish):
    till.bill(booking)
    key, row = uuid.uuid7(), till.charged_row(booking, dish.name)

    first, _now = till.found(booking, "", 2, key=key, row=row)
    again, saved_now = till.found(booking, "", 2, key=key, row=row)

    assert (again, saved_now) == (first, False)
    assert till.owned([dish]) == [98]


def test_godown_21_a_key_used_on_another_row_is_not_found(till, booking, dish):
    other = till.back({dish: 5}, {dish.name: (4, 0)})
    till.bill(booking)
    till.bill(other)
    key = uuid.uuid7()
    till.found(booking, dish.name, 1, key=key)

    with pytest.raises(Http404):
        till.found(other, dish.name, 1, key=key)


def test_godown_21_a_wrong_tap_is_undone_and_the_piece_leaves_the_stock_again(till, booking, dish):
    till.bill(booking)
    step, _now = till.found(booking, dish.name, 2)

    (undone,), done_now = till.undo_came_back(step, now=at(14))

    assert done_now
    assert (undone.undone_by, undone.undone_at) == (till.person, at(14))
    assert till.charged(booking) == {(dish.name, "missing"): 3, (dish.name, "broken"): 1}
    assert till.counts_of_item(dish)[-1][:2] == ("charged", -2)
    assert till.owned([dish]) == [96]
    assert not till.undo_came_back(step)[1]
    till.assert_everything_agrees()


def test_godown_21_a_found_piece_that_went_out_again_was_really_found(till):
    dish = till.item(4, name="Chafing dish")
    booking = till.back({dish: 4}, {dish.name: (1, 0)})
    till.bill(booking)
    step, _now = till.found(booking, dish.name, 2)
    till.leaves(till.booked({dish: 2}))

    with pytest.raises(ValidationError, match="Only 1 of them are in the godown now"):
        till.undo_came_back(step)

    assert till.owned([dish]) == [3]


def test_bill_13_and_godown_21_after_the_cancel_a_found_piece_is_recovered_and_counted_once(
    till, booking, dish
):
    bill, _now = till.bill(booking)
    finder = UserFactory()
    row = till.charged_row(booking, dish.name)
    step, _now = till.found(booking, "", 2, row=row, now=at(14))
    GoneStep.objects.for_business(till.business).filter(pk=step.pk).update(made_by=finder)

    till.cancel_bill(bill, why="came_back", now=at(15))

    # It was in the count already, so only the other two go back into it.
    assert [change[:2] for change in till.counts_of_item(dish)[1:]] == [
        ("charged", -4),
        ("came_back", 2),
        ("bill_cancelled", 2),
    ]
    assert till.owned([dish]) == [100]
    assert till.gone(booking) == {(dish.name, "missing"): 1, (dish.name, "broken"): 1}
    # The page says that they came back whole, with who found them and when.
    (back,) = till.times_back(booking)
    assert (back.pieces, back.found) == ({"whole": 2, "broken": 0}, 0)
    assert (back.first.made_by, back.first.made_at) == (finder, at(14))
    till.assert_everything_agrees()


def test_godown_21_two_bills_one_after_the_other_never_mix_what_was_found(till, booking, dish):
    first, _now = till.bill(booking)
    till.found(booking, dish.name, 1)
    till.cancel_bill(first)
    second, _now = till.bill(booking)
    assert till.owned([dish]) == [97]
    till.found(booking, dish.name, 1)
    till.cancel_bill(second)

    assert till.owned([dish]) == [100]
    assert till.gone(booking) == {(dish.name, "missing"): 1, (dish.name, "broken"): 1}
    # Both can still be undone: then they are missing again.
    for back in till.times_back(booking):
        till.undo_came_back(back.first)
    assert till.gone(booking)[dish.name, "missing"] == 3
    till.assert_everything_agrees()


# Borrowed pieces


def test_godown_23_a_borrowed_piece_is_charged_and_found_with_no_change_of_any_count(
    till, with_a_fountain, dish
):
    booking = with_a_fountain
    bill, _now = till.bill(booking)

    assert [line[1:] for line in till.lines(bill) if line[0] == "missing"] == [
        ("Fountain", 1, 9000, 9000)
    ]
    till.found(booking, "Fountain", 1)

    assert till.counts_of_item(dish)[1:] == []
    # Its owner waits for both now (BORROW-4).
    assert till.owed(booking) == {"Fountain": 2}
    till.cancel_bill(bill)
    assert (till.gone(booking), till.owed(booking)) == ({}, {"Fountain": 2})
    till.assert_everything_agrees()


def test_godown_21_a_found_fountain_that_its_owner_has_again_stays_found(till, with_a_fountain):
    booking = with_a_fountain
    till.bill(booking)
    step, _now = till.found(booking, "Fountain", 1)
    till.give_back(booking, "Fountain", 2)

    with pytest.raises(ValidationError, match="went back to their owner already"):
        till.undo_came_back(step)


# ---------------------------------------------------------------------------
# Any story


def test_after_any_mix_of_stories_the_stock_the_pieces_and_the_balance_equal_their_rows(till):
    """Counts, pieces that come back, bills, cancels, pieces that are found, and payments, by
    chance. After every step all of it is counted by hand from the rows."""
    pick = random.Random(26)  # noqa: S311
    items = [till.item(50, name=f"Item {n}", rent=Decimal("33.35")) for n in range(2)]
    bookings = [
        till.back(
            {item: 9 for item in items},
            {"Item 0": (5, 1), "Fountain": (1, 0)},
            borrowed={uuid.uuid7(): FOUNTAIN},
        )
        for _ in range(2)
    ]
    for booking in bookings:
        price_of_the_fountain(till, booking)
    done, refused = set(), 0

    def count(booking):
        back = {item.name: (pick.randint(6, 9), pick.randint(0, 2)) for item in items}
        till.counted(booking, back | {"Fountain": (pick.randint(1, 2), pick.randint(0, 1))})

    def come_back(booking):
        missing = [one.row for one in gone_of(*till.place, booking).rows if one.kind == "missing"]
        row = pick.choice(missing)
        till.came_back(booking, "", whole=pick.randint(0, 2), broken=pick.randint(0, 1), row=row)

    def find(booking):
        row = pick.choice(gone_of(*till.place, booking).charged).row
        till.found(booking, "", pick.randint(1, 2), row=row)

    def undo(booking):
        till.undo_came_back(pick.choice(till.times_back(booking)).first)

    def bill(booking):
        charge = {pick.choice(["transport", "setup"]): pick.randint(0, 900)}
        till.bill(booking, charges=charge, discount=5, round_to=pick.choice(list(RoundTo)))

    def cancel(booking):
        till.cancel_bill(pick.choice(till.bills(booking)))

    def pay(booking):
        till.pay(booking, cash(pick.randint(1, 900)))

    def correct(booking):
        payment = pick.choice(till.payments(booking))
        till.correct(payment, cash(pick.randint(1, 900)))

    before_the_bill = [count, come_back, come_back, undo, bill, bill, pay]
    after_it = [find, find, undo, cancel, cancel, pay, correct]
    for _ in range(80):
        booking = till.saved(pick.choice(bookings))
        # Now and then one that is refused there.
        is_billed = (booking.status == Status.BILLED) != (pick.random() < 0.2)
        act = pick.choice(after_it if is_billed else before_the_bill)
        try:
            with transaction.atomic():
                act(booking)
            done.add(act.__name__)
        except ValidationError:
            refused += 1
        except IndexError:
            # Nothing there to act on.
            continue
        till.assert_everything_agrees()
        assert_the_stock_agrees(till, items)
        assert_the_money_agrees(till, bookings)

    assert done == {act.__name__ for act in [*before_the_bill, *after_it]}
    assert refused > 5


def assert_the_stock_agrees(till, items):
    """50 of each, less what is charged and not found: the count was only ever moved by a bill."""
    steps = GoneStep.objects.for_business(till.business).filter(undone_at=None)
    for item in items:
        of_it = steps.filter(gone__line__item=item)
        charged = sum(one.pieces for one in of_it.filter(step=Step.CHARGED))
        found = sum(one.pieces for one in of_it.filter(step=Step.FOUND))
        assert pieces_owned(*till.place, [item])[item.pk] == 50 - charged + found
    assert Item.objects.for_business(till.business).count() == len(items)


def assert_the_money_agrees(till, bookings):
    """Each balance is the sum of its rows, whatever way it is asked for."""
    for booking in bookings:
        counted = [bill for bill in till.bills(booking) if bill.cancelled_at is None]
        assert len(counted) == (till.saved(booking).status == Status.BILLED)
        paid = sum(one.amount for one in till.payments(booking) if one.corrected_at is None)
        assert till.paid(booking) == paid
        if not counted:
            assert till.balance(booking) is None
            continue
        (bill,) = counted
        amounts = [amount for *_line, amount in till.lines(bill)]
        assert till.balance(booking) == sum(amounts) - bill.discount + bill.round_off - paid
        assert till.money(till.saved(booking)).so_far.balance == till.balance(booking)


def test_avail_6_what_was_charged_is_not_even_read_when_somebody_looks_at_what_is_free(
    till, monkeypatch
):
    """It holds nothing, and every season adds more of it."""
    dish = till.item(100, name="Dish")
    till.bill(till.back({dish: 9}, {"Dish": (7, 1)}))
    still_open = till.back({dish: 5}, {"Dish": (4, 0)})
    read = []
    as_it_stands = godown._as_it_stands
    monkeypatch.setattr(godown, "_as_it_stands", lambda row: read.append(row) or as_it_stands(row))

    found = all_gone(*till.place)

    assert [(one.booking, one.pieces) for one in found] == [(still_open, 1)]
    assert [row.count.booking for row in read] == [still_open]
