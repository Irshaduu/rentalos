"""Two people with one booking's money at the same moment (docs/rules/bills.md, BILL-20), its final
bill, its cancel, and what waits to be given back among them.

Each call has its own thread and its own connection to PostgreSQL. Which one comes first is left to
chance, so these run a few times.
"""

import re
import uuid
from decimal import Decimal
from functools import partial

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bills.services import TotalChanged
from apps.bills.tests.conftest import cash, upi
from apps.bookings.models import Status
from apps.bookings.paid import paid_so_far
from apps.bookings.services import Edit, PiecesShort
from apps.bookings.tests.conftest import NOW
from apps.bookings.tests.test_at_once import ORDER, split, tables_locked
from apps.core.tests.at_once import at_once
from apps.stock.services import edit_item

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


# ---------------------------------------------------------------------------
# Money to give back


@pytest.fixture
def cancelled(desk):
    """Two cancelled bookings of one customer, each with 1,000 on it."""
    bookings = [desk.booked({desk.item(5): 1}) for _ in range(2)]
    for one in bookings:
        desk.pay(one, cash(1000))
        desk.cancel(one)
    return bookings


def test_bill_22_two_people_never_give_back_or_keep_more_than_waits(desk):
    for _ in range(TIMES):
        booking = desk.booked({desk.item(5): 1})
        desk.pay(booking, cash(1000))
        desk.cancel(booking)

        done, refused = split(
            at_once(partial(desk.money_back, booking, cash(700)), partial(desk.keep, booking, 700))
        )

        assert (len(done), [type(one) for one in refused]) == (1, [ValidationError])
        assert desk.waits(booking) == 300


def test_bill_20_and_23_a_double_tap_on_a_move_moves_it_once(desk, cancelled):
    booking, _other = cancelled
    to = desk.booked({desk.item(5): 1})
    for turn in range(1, TIMES + 1):
        key = uuid.uuid7()

        answers = at_once(*[partial(desk.move, booking, to, 100, key=key)] * 3)

        assert sorted(done_now for _row, done_now in answers) == [False, False, True]
        assert (desk.waits(booking), desk.paid(to)) == (1000 - 100 * turn, 100 * turn)


def test_bill_23_two_moves_the_other_way_round_never_wait_for_each_other(till, dish):
    """Both bookings are locked by key, whichever of them the money leaves. Each of these two was
    paid too much, so neither takes any: what counts is that both people get that answer."""
    pair = []
    for _ in range(2):
        booking = till.back({dish: 4})
        till.pay(booking, cash(1300))
        till.bill(booking)
        pair.append(booking)
    first, second = pair

    for _ in range(TIMES):
        answers = at_once(
            partial(till.move, first, second, 100), partial(till.move, second, first, 100)
        )

        assert [type(one) for one in answers] == [ValidationError] * 2
    assert (till.waits(first), till.waits(second)) == (300, 300)


def test_bill_18_and_23_a_move_and_a_payment_never_take_a_balance_below_0(till, dish):
    for _ in range(TIMES):
        booking = till.booked({dish: 40})
        till.pay(booking, cash(700))
        till.cancel(booking)
        due = till.back({dish: 4})
        till.bill(due)

        done, refused = split(
            at_once(partial(till.move, booking, due, 700), partial(till.pay, due, upi(700)))
        )

        assert (len(done), [type(one) for one in refused]) == (1, [ValidationError])
        assert till.balance(due) == 300


def test_bill_27_a_correction_and_money_given_back_see_each_other(desk):
    """Either the payment is corrected and nothing waits, or its money is given back first and the
    correction is refused."""
    for _ in range(TIMES):
        booking = desk.booked({desk.item(5): 1})
        (payment,), _now = desk.pay(booking, cash(1000))
        desk.cancel(booking)

        done, refused = split(
            at_once(
                partial(desk.money_back, booking, cash(1000)),
                partial(desk.correct, payment, why="typed_twice"),
            )
        )

        assert (len(done), [type(one) for one in refused]) == (1, [ValidationError])
        assert desk.paid(booking) == 0


def test_bill_26_two_people_who_correct_one_move_from_its_two_sides_mark_it_once(desk, cancelled):
    booking, _other = cancelled
    to = desk.booked({desk.item(5): 1})
    for _ in range(TIMES):
        (left,), _now = desk.move(booking, to, 100)
        arrived = desk.payments(to)[-1]

        done, refused = split(
            at_once(partial(desk.take_back, left), partial(desk.take_back, arrived))
        )

        assert (len(done), [type(one) for one in refused]) == (1, [ValidationError])
        assert (desk.waits(booking), desk.paid(to)) == (1000, 0)


def test_avail_16_money_that_waits_locks_its_bookings_by_key_and_then_reads_the_clock(
    desk, cancelled, monkeypatch
):
    """The one order of locks (ADR-0021): each of these takes bookings only, two of them by key."""
    booking, other = cancelled
    to = desk.booked({desk.item(5): 1})
    (moved,), _now = desk.move(other, to, 5)
    (kept,), _now = desk.keep(other, 5)
    one, two = ["bookings_booking"], ["bookings_booking"] * 2
    acts = {
        "give back": (lambda: desk.money_back(booking, cash(5), now=None), one),
        "keep": (lambda: desk.keep(booking, 5, now=None), one),
        "move": (lambda: desk.move(booking, to, 5, now=None), two),
        "correct what was kept": (lambda: desk.take_back(kept, now=None), one),
        "correct a move": (lambda: desk.take_back(moved, now=None), two),
    }
    for name, (act, locked) in acts.items():
        with CaptureQueriesContext(connection) as queries:
            read_after = []

            def clock(queries=queries, read_after=read_after):
                read_after.append(tables_locked(queries.captured_queries))
                return NOW

            monkeypatch.setattr(timezone, "now", clock)
            act()
            monkeypatch.undo()

            assert tables_locked(queries.captured_queries) == locked, name
        assert read_after, name
        assert all(seen == locked for seen in read_after), name


def bookings_locked(queries):
    """The key of each booking that was locked, in the order of the locks."""
    asked = re.compile(r'"bookings_booking"\."id" = \'?([0-9a-f-]{32,36})')
    return [
        uuid.UUID(asked.search(query["sql"])[1])
        for query in queries
        if "FOR NO KEY UPDATE" in query["sql"]
    ]


def test_avail_16_a_move_and_its_correction_lock_the_lower_key_first_whichever_side_asks(desk):
    """In two threads the wrong order fails only now and then. So this reads which booking each lock
    asks for (ADR-0021)."""

    def with_money_that_waits():
        booking = desk.booked({desk.item(5): 1})
        desk.pay(booking, cash(1000))
        return booking

    # Keys rise with time. One move goes to the higher key, the other one to the lower.
    low_from, high_to = with_money_that_waits(), desk.booked({desk.item(5): 1})
    low_to, high_from = desk.booked({desk.item(5): 1}), with_money_that_waits()
    for one, to in ((low_from, high_to), (high_from, low_to)):
        desk.cancel(one)
        in_order = sorted([one.pk, to.pk])
        for side in (one, to):
            with CaptureQueriesContext(connection) as queries:
                desk.move(one, to, 5)
            assert bookings_locked(queries.captured_queries) == in_order

            row = desk.payments(side)[-1]
            with CaptureQueriesContext(connection) as queries:
                desk.take_back(row)
            assert bookings_locked(queries.captured_queries) == in_order
    assert low_from.pk < high_to.pk
    assert low_to.pk < high_from.pk


# ---------------------------------------------------------------------------
# The final bill


@pytest.fixture
def dish(till):
    return till.item(1000, name="Chafing dish", rent=Decimal(250))


def test_bill_7_a_double_tap_at_one_moment_makes_one_bill(till, dish):
    for turn in range(1, TIMES + 1):
        booking = till.back({dish: 4}, {dish.name: (3, 0)})
        key, seen = uuid.uuid7(), till.draft(booking).mark

        answers = at_once(*[partial(till.bill, booking, key=key, seen=seen)] * 3)

        assert sorted(made_now for _bill, made_now in answers) == [False, False, True]
        assert {bill.number for bill, _now in answers} == {f"26-27/{turn:04d}"}
        assert till.owned([dish]) == [1000 - turn]


def test_bill_7_two_people_who_make_it_at_one_moment_make_one_bill(till, dish):
    for turn in range(1, TIMES + 1):
        booking = till.back({dish: 4}, {dish.name: (3, 0)})
        seen = till.draft(booking).mark

        made, refused = split(at_once(*[partial(till.bill, booking, seen=seen)] * 2))

        ((bill, made_now),), (error,) = made, refused
        assert made_now
        assert error.messages == ["Its final bill is made already."]
        assert [bill] == till.bills(booking)
        assert till.owned([dish]) == [1000 - turn]
        till.assert_everything_agrees()


def test_bill_12_two_bills_at_one_moment_never_take_one_number_or_skip_one(till, dish):
    """Also the first two of a year, when no counter is there yet."""
    bookings = [till.back({dish: 1}) for _ in range(6)]

    answers = at_once(*[partial(till.bill, one, seen=till.draft(one).mark) for one in bookings])

    numbers = sorted(bill.number for bill, _now in answers)
    assert numbers == [f"26-27/{n:04d}" for n in range(1, 7)]


def test_bill_18_and_20_two_payments_at_one_moment_never_take_the_balance_below_0(till, dish):
    for _ in range(TIMES):
        booking = till.back({dish: 4})
        till.bill(booking)

        paid, refused = split(
            at_once(partial(till.pay, booking, cash(700)), partial(till.pay, booking, upi(700)))
        )

        assert len(paid) == 1
        assert [type(one) for one in refused] == [ValidationError]
        assert till.balance(booking) == 300


def test_bill_18_a_payment_and_a_correction_at_one_moment_see_each_other(till, dish):
    """700 of 1,000 is paid. More of it, and a right payment of 1,000 in its place, never both
    count."""
    for _ in range(TIMES):
        booking = till.back({dish: 4})
        till.bill(booking)
        (wrong,), _now = till.pay(booking, cash(700))

        done, refused = split(
            at_once(partial(till.pay, booking, upi(300)), partial(till.correct, wrong, cash(1000)))
        )

        assert (len(done), [type(one) for one in refused]) == (1, [ValidationError])
        assert till.balance(booking) == 0


def test_bill_8_a_charge_at_the_moment_of_the_bill_is_on_it_or_is_refused(till, dish):
    for _ in range(TIMES):
        booking = till.back({dish: 4})
        seen = till.draft(booking).mark

        made, charged = at_once(
            partial(till.bill, booking, seen=seen), partial(till.charge, booking, transport=50)
        )

        if isinstance(made, Exception):
            # The charge was first, so the person looks at the new total.
            assert isinstance(made, TotalChanged)
            assert (charged[1], till.bills(booking)) == (True, [])
        else:
            assert isinstance(charged, ValidationError)
            assert till.total(made[0]) == 1000


def test_bill_9_and_10_a_price_that_changes_at_the_moment_of_the_bill_is_one_story(till, dish):
    """The page showed the price of the item, which had none on the day of the count."""
    for turn in range(TIMES):
        lamp = till.item(10, purchase_price=None)
        booking = till.back({lamp: 4}, {lamp.name: (3, 0)})
        edit = partial(edit_item, till.business, lamp.pk, till.person)
        edit(changes={"purchase_price": Decimal(100)})
        seen = till.draft(booking).mark

        made, _edited = at_once(
            partial(till.bill, booking, seen=seen), partial(edit, changes={"purchase_price": 200})
        )

        if isinstance(made, TotalChanged):
            assert till.draft(booking).sums.gone == 200, turn
        else:
            assert [line[-1] for line in till.lines(made[0]) if line[0] == "missing"] == [100]


def test_bill_13_and_20_a_cancel_and_a_payment_at_one_moment_lose_no_money(till, dish):
    """The payment belongs to the booking, so it counts whichever comes first."""
    for _ in range(TIMES):
        booking = till.back({dish: 4}, {dish.name: (3, 0)})
        bill, _now = till.bill(booking)

        cancelled, paid = at_once(
            partial(till.cancel_bill, bill), partial(till.pay, booking, cash(500))
        )

        assert (cancelled[1], paid[1]) == (True, True)
        assert till.saved(booking).status == Status.BACK
        assert (till.paid(booking), till.balance(booking)) == (500, None)
    assert till.owned([dish]) == [1000]


def test_bill_13_and_godown_21_a_cancel_and_a_found_piece_at_one_moment_count_it_once(till, dish):
    for _ in range(TIMES):
        booking = till.back({dish: 4}, {dish.name: (2, 0)})
        bill, _now = till.bill(booking)
        row = till.charged_row(booking, dish.name)

        cancelled, found = at_once(
            partial(till.cancel_bill, bill), partial(till.found, booking, "", 1, row=row)
        )

        assert cancelled[1]
        still_open = 2 if isinstance(found, ValidationError) else 1
        assert till.gone(booking) == {(dish.name, "missing"): still_open}
        assert till.owned([dish]) == [1000]
        till.assert_everything_agrees()


def test_godown_21_two_who_find_the_same_piece_at_one_moment_find_it_once(till, dish):
    for turn in range(1, TIMES + 1):
        booking = till.back({dish: 4}, {dish.name: (3, 0)})
        till.bill(booking)
        row = till.charged_row(booking, dish.name)

        found, refused = split(at_once(*[partial(till.found, booking, "", 1, row=row)] * 2))

        assert (len(found), len(refused)) == (1, 1)
        assert till.owned([dish]) == [1000], turn


def test_book_15_a_bill_and_a_change_of_what_was_borrowed_at_one_moment_are_one_story(till, dish):
    """The cost to us is on no bill, so both go through. The name of the event is on it, so a change
    of that is on the bill, or refused after it."""
    fountain = {"name": "Fountain", "lender": "Lotus", "pieces": 1, "rent": Decimal(9)}
    for _ in range(TIMES):
        booking = till.back({dish: 4}, borrowed={uuid.uuid7(): fountain})
        key, seen = till.borrowed(booking, "Fountain").pk, till.draft(booking).mark

        made, cost, event = at_once(
            partial(till.bill, booking, seen=seen),
            partial(till.change, booking, borrowed={key: Edit({"cost": None}, {"cost": 5})}),
            partial(till.change, booking, changes={"event": "Reception"}),
        )

        assert (made[1], cost[1]) == (True, True)
        assert till.borrowed(booking, "Fountain").cost == 5
        renamed = not isinstance(event, ValidationError)
        assert made[0].event == ("Reception" if renamed else "Wedding")
        assert till.saved(booking).event == made[0].event


def test_avail_16_a_bill_that_takes_pieces_out_and_a_new_booking_never_wait_for_each_other(
    till, dish
):
    """Both lock the item. The pieces were gone already, so nobody was promised them."""
    for _ in range(TIMES):
        booking = till.back({dish: 4}, {dish.name: (3, 0)})
        left = till.owned([dish])[0]
        seen = till.draft(booking).mark
        estimate = till.make({dish: left}, day=22)

        made, booked = at_once(partial(till.bill, booking, seen=seen), partial(till.book, estimate))

        assert made[1]
        assert isinstance(booked, PiecesShort)
        assert till.short(estimate) == {dish.name: 1}


def test_avail_16_every_service_of_a_bill_takes_its_locks_in_the_one_order(till, dish, monkeypatch):
    def gone():
        return till.back({dish: 4}, {dish.name: (3, 0)})

    to_charge, to_bill, billed, to_find = gone(), gone(), gone(), gone()
    bill, _now = till.bill(billed)
    till.bill(to_find)
    seen = till.draft(to_bill).mark
    acts = {
        "charge": lambda: till.charge(to_charge, transport=5),
        "bill": lambda: till.bill(to_bill, seen=seen, now=None),
        "found": lambda: till.found(to_find, dish.name, 1, now=None),
        "cancel": lambda: till.cancel_bill(bill, now=None),
    }
    locked, read_after = {}, {}
    for name, act in acts.items():
        with CaptureQueriesContext(connection) as queries:
            reads = []

            def clock(queries=queries, reads=reads):
                reads.append(len(tables_locked(queries.captured_queries)))
                return NOW

            monkeypatch.setattr(timezone, "now", clock)
            act()
            monkeypatch.undo()
            locked[name] = tables_locked(queries.captured_queries)
        read_after[name] = reads

    assert locked == {
        "charge": ["bookings_booking"],
        "bill": ["bookings_booking", "stock_item", "bills_billcounter"],
        "found": ["bookings_booking", "stock_item"],
        "cancel": ["bookings_booking", "stock_item"],
    }
    for tables in locked.values():
        assert tables == sorted(tables, key=ORDER.index)
    # The clock is read after the locks. The number of a bill needs its day, so there it is read
    # just before the counter.
    assert min(read_after["found"]) == min(read_after["cancel"]) == 2
    assert min(read_after["bill"]) == 2
