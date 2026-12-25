"""The final bill: what it adds up to, what is in its way, its number and its own copy
(docs/rules/bills.md, BILL-3 to BILL-12). Its cancel, what it does to the stock and what is found
later: test_cancelled_bill.py. The balance: test_balance.py.

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bills.models import (
    BillCounter,
    Charge,
    ExtraCharge,
    FinalBill,
    LineKind,
    RoundTo,
    financial_year_of,
)
from apps.bills.selectors import draft_of, find_bill, round_off_of, saved_charges
from apps.bills.services import TotalChanged
from apps.bills.tests.conftest import Till
from apps.bills.tests.factories import FinalBillFactory, FinalBillLineFactory
from apps.bookings.models import Status
from apps.bookings.selectors import booking_page
from apps.bookings.services import put_together
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to
from apps.customers.tests.factories import CustomerFactory
from apps.godown.services import set_borrowed_price
from apps.stock.services import edit_item

pytestmark = pytest.mark.django_db

FOUNTAIN = {"name": "Fountain", "lender": "Lotus Events", "pieces": 2, "rent": Decimal(900)}


@pytest.fixture
def dish(till):
    """An item with a rent of 250, which costs 3,200."""
    return till.item(100, name="Chafing dish", rent=Decimal("250.00"))


@pytest.fixture
def booking(till, dish):
    """40 dishes and 2 borrowed fountains: a rent of 11,800. 3 dishes are missing and 1 is broken,
    which is 12,800."""
    return till.back({dish: 40}, {"Chafing dish": (37, 1)}, borrowed={uuid.uuid7(): FOUNTAIN})


@pytest.fixture
def whole(till, dish):
    """40 dishes, all back: a rent of 10,000."""
    return till.back({dish: 40})


def status_of(till, booking):
    return till.saved(booking).status


# ---------------------------------------------------------------------------
# What it adds up to


def test_bill_3_it_is_the_rent_the_charges_and_what_is_gone_less_the_discount(till, booking):
    till.charge(booking, transport="1500.50", washing=400)

    sums = till.draft(booking, discount=500).sums

    assert (sums.rent, sums.charges, sums.gone) == (11800, Decimal("1900.50"), 12800)
    assert sums.before_discount == Decimal("26500.50")
    assert (sums.discount, sums.round_off, sums.total) == (500, 0, Decimal("26000.50"))


def test_bill_3_the_saved_bill_has_the_sums_that_the_page_showed(till, booking):
    till.charge(booking, transport="1500.50", washing=400)
    typed = {"discount": 500, "round_to": RoundTo.DOWN}
    shown = till.draft(booking, **typed).sums

    bill, made_now = till.bill(booking, **typed)

    assert made_now
    assert till.total(bill) == shown.total == 26000
    assert till.lines(bill) == [
        ("rent", "Chafing dish", 40, 250, 10000),
        ("borrowed", "Fountain", 2, 900, 1800),
        ("charge", "Transport", None, None, Decimal("1500.50")),
        ("charge", "Washing", None, None, 400),
        ("missing", "Chafing dish", 3, 3200, 9600),
        ("broken", "Chafing dish", 1, 3200, 3200),
    ]
    assert (bill.discount, bill.round_off) == (500, Decimal("-0.50"))
    assert (bill.made_by, bill.made_at, bill.day) == (till.person, NOW, on(12))


def test_bill_3_the_items_stand_in_the_order_of_the_loading_sheet(till, dish):
    first = till.item(10, name="Arch", category=dish.category)

    bill, _now = till.bill(till.back({dish: 1, first: 2}))

    assert [name for _kind, name, *_rest in till.lines(bill)] == ["Arch", "Chafing dish"]


# The extra charges


def test_bill_4_each_charge_is_one_total_and_only_what_was_changed_is_saved(till, whole):
    assert till.charge(whole, transport=1500, setup=600)[1]

    # Another person opened the page before that, and typed only the washing.
    assert till.charge(whole, washing=400)[1]
    till.charge(whole, transport=1200)

    assert saved_charges(*till.place, whole) == {
        Charge.TRANSPORT: 1200,
        Charge.SETUP: 600,
        Charge.WASHING: 400,
    }
    # They make no bill.
    assert status_of(till, whole) == Status.BACK
    assert till.bills(whole) == []


def test_bill_4_an_empty_charge_is_not_on_the_bill_and_the_same_one_is_no_change(till, whole):
    till.charge(whole, transport=1500, washing=400)

    assert not till.charge(whole, washing=400)[1]
    till.charge(whole, transport=0)
    bill, _now = till.bill(whole)

    assert [name for kind, name, *_rest in till.lines(bill) if kind == LineKind.CHARGE] == [
        "Washing"
    ]
    # A charge of 0 that was never saved makes no row.
    assert not till.charge(till.booked({till.item(5): 1}), setup=0)[1]
    assert ExtraCharge.objects.filter(charge=Charge.SETUP).count() == 0


def test_bill_4_they_are_typed_from_the_booking_on_until_its_final_bill(till, dish):
    def typed_on(booking):
        try:
            return till.charge(booking, transport=100)[1]
        except ValidationError as refused:
            return refused.messages[0]

    booked, out = till.booked({dish: 1}), till.booked({dish: 1})
    till.leaves(out)
    billed = till.back({dish: 1})
    till.bill(billed)
    estimate, cancelled = till.make({dish: 1}), till.booked({dish: 1})
    till.cancel(cancelled)

    assert [typed_on(one) for one in (booked, out, till.back({dish: 1}))] == [True, True, True]
    assert typed_on(estimate) == "It is Estimate now, so its charges cannot change."
    assert typed_on(billed) == "It is Billed now, so its charges cannot change."
    assert typed_on(cancelled) == "It is Cancelled now, so its charges cannot change."


def test_bill_4_what_is_typed_with_the_bill_is_saved_with_it(till, whole):
    till.charge(whole, transport=1500)

    bill, _now = till.bill(whole, charges={Charge.WASHING: 400})

    assert till.total(bill) == 11900
    assert saved_charges(*till.place, whole) == {Charge.TRANSPORT: 1500, Charge.WASHING: 400}


# The discount and the round-off


def test_bill_5_the_discount_goes_from_0_up_to_all_of_it(till, whole):
    till.charge(whole, transport=500)

    assert till.draft(whole, discount=10500).discount_problem == ""
    with pytest.raises(ValidationError) as refused:
        till.bill(whole, discount="10500.01")

    assert refused.value.message_dict == {
        "discount": ["The discount can be at most ₹10,500, all of the bill."]
    }
    assert till.bills(whole) == []
    bill, _now = till.bill(whole, discount=10500)
    assert (till.total(bill), till.balance(whole)) == (0, 0)


@pytest.mark.parametrize(
    ("amount", "down", "up"),
    [
        ("48763", "-3", "7"),
        ("48760", "0", "0"),
        ("48769.99", "-9.99", "0.01"),
        ("48760.01", "-0.01", "9.99"),
        ("7", "-7", "3"),
        ("0", "0", "0"),
    ],
)
def test_bill_6_the_round_off_is_down_none_or_up_to_the_nearest_10(amount, down, up):
    amount = Decimal(amount)

    assert round_off_of(amount, RoundTo.DOWN) == Decimal(down)
    assert round_off_of(amount, RoundTo.NONE) == 0
    assert round_off_of(amount, RoundTo.UP) == Decimal(up)


def test_bill_6_the_page_offers_each_way_with_its_total_when_there_is_something_to_round(
    till, whole
):
    assert till.draft(whole).round_off_ways == []

    ways = till.draft(whole, discount=37, round_to=RoundTo.UP).round_off_ways

    assert [(one.way, one.total, one.is_picked) for one in ways] == [
        (RoundTo.DOWN, 9960, False),
        (RoundTo.NONE, 9963, False),
        (RoundTo.UP, 9970, True),
    ]


@pytest.mark.parametrize("round_off", ["10", "-10", "2950.50"])
def test_bill_6_postgresql_refuses_a_round_off_of_10_or_more(round_off):
    with pytest.raises(IntegrityError, match="round_off_is_small"), transaction.atomic():
        FinalBillFactory(round_off=Decimal(round_off))


# ---------------------------------------------------------------------------
# When it can be made


def test_bill_7_only_a_booking_that_is_back_gets_one(till, dish):
    estimate, booked, out = till.make({dish: 1}), till.booked({dish: 1}), till.booked({dish: 1})
    till.leaves(out)
    cancelled = till.booked({dish: 1})
    till.cancel(cancelled)

    for booking in (estimate, booked, out, cancelled):
        with pytest.raises(ValidationError, match="made once it is Back"):
            till.bill(booking)
        assert till.bills(booking) == []

    booking = till.back({dish: 1})
    bill, made_now = till.bill(booking)
    assert made_now
    assert till.the_bill(booking) == bill
    assert status_of(till, booking) == Status.BILLED


def test_bill_7_a_booking_has_at_most_one_that_counts(till, whole):
    bill, _now = till.bill(whole)

    with pytest.raises(ValidationError, match="made already"):
        till.bill(whole)
    with pytest.raises(IntegrityError, match="one_that_counts"), transaction.atomic():
        FinalBillFactory(branch=till.branch, booking=whole)

    assert till.bills(whole) == [bill]


def test_bill_7_the_page_of_the_booking_says_who_billed_it_and_when(till, whole):
    till.bill(whole, now=at(13, 11))

    steps = booking_page(*till.place, whole.pk, now=at(13, 12), with_money=True).steps

    assert [(step.name, step.state) for step in steps][-3:] == [
        ("Back", "done"),
        ("Final bill", "now"),
        ("Paid", "next"),
    ]
    assert (steps[4].change.made_by, steps[4].change.made_at) == (till.person, at(13, 11))


# What moved since the person saw the total


def moves(till, booking, dish):
    """Everything that can move a bill after its page showed the total."""
    return {
        "a charge": lambda: till.charge(booking, transport=100),
        "a piece that came back": lambda: till.came_back(booking, dish.name, whole=1),
        "a piece that came back broken": lambda: till.came_back(booking, dish.name, broken=1),
        "a new count": lambda: till.counted(booking, {dish.name: (38, 1)}),
        # With the same total: one less is missing, and one more is broken.
        "a count with the same sum": lambda: till.counted(booking, {dish.name: (38, 2)}),
    }


@pytest.mark.parametrize("what", ["a charge", "a piece that came back", "a new count"])
def test_bill_8_when_anything_moved_nothing_is_saved_and_the_new_total_is_said(
    till, booking, dish, what
):
    seen = till.draft(booking).mark
    moves(till, booking, dish)[what]()
    owned = till.owned([dish])

    with pytest.raises(TotalChanged) as refused:
        till.bill(booking, seen=seen, charges={Charge.WASHING: 50})

    total = till.draft(booking, charges={Charge.WASHING: 50}).sums.total
    assert f"The total is ₹{total:,.0f} now." in str(refused.value)
    assert till.bills(booking) == []
    assert Charge.WASHING not in saved_charges(*till.place, booking)
    assert status_of(till, booking) == Status.BACK
    assert till.owned([dish]) == owned
    assert BillCounter.objects.count() == 0


@pytest.mark.parametrize("what", ["a piece that came back broken", "a count with the same sum"])
def test_bill_8_also_when_the_total_is_the_same_and_its_lines_are_not(till, booking, dish, what):
    before = till.draft(booking)
    moves(till, booking, dish)[what]()

    assert till.draft(booking).sums.total == before.sums.total
    with pytest.raises(TotalChanged):
        till.bill(booking, seen=before.mark)
    assert till.bills(booking) == []


def test_bill_8_a_page_from_before_a_cancelled_bill_makes_none(till, whole):
    """Somebody cancelled it to put it right, and that is not done yet."""
    seen = till.draft(whole).mark
    bill, _now = till.bill(whole)
    till.cancel_bill(bill)

    with pytest.raises(TotalChanged):
        till.bill(whole, seen=seen)

    assert till.bills(whole) == [bill]


def test_bill_8_no_mark_at_all_saves_nothing(till, whole):
    with pytest.raises(TotalChanged):
        till.bill(whole, seen="")


# A price that is not known, and a count that is too low


def test_bill_9_a_missing_piece_with_no_price_stops_it_and_the_item_is_named(till):
    lamp = till.item(20, name="Brass lamp", purchase_price=None)
    booking = till.back(
        {lamp: 5}, {"Brass lamp": (4, 0), "Fountain": (1, 0)}, borrowed={uuid.uuid7(): FOUNTAIN}
    )

    with pytest.raises(ValidationError) as refused:
        till.bill(booking)

    assert refused.value.messages == [
        "No price yet: Brass lamp, Fountain, borrowed. Type what one costs first."
    ]
    assert till.bills(booking) == []
    # It is never read as 0: the lines without a price are not among the sums either.
    assert till.draft(booking).sums.gone_lines == []

    edit_item(till.business, lamp.pk, till.person, changes={"purchase_price": Decimal(4000)})
    fountain = till.borrowed(booking, "Fountain")
    set_borrowed_price(*till.place, fountain.pk, till.person, price=Decimal(9000), now=NOW)
    bill, _now = till.bill(booking)
    assert [line[1:] for line in till.lines(bill) if line[0] == "missing"] == [
        ("Brass lamp", 1, 4000, 4000),
        ("Fountain", 1, 9000, 9000),
    ]


def test_bill_9_it_never_takes_out_more_pieces_than_are_counted(till):
    """12 left where the stock says 10, and none came back (GODOWN-8)."""
    dish = till.item(10, name="Chafing dish")
    booking = till.booked({dish: 10})
    till.leaves(booking, {"Chafing dish": 12})
    till.counted(booking, {"Chafing dish": (0, 0)})

    with pytest.raises(ValidationError) as refused:
        till.bill(booking)

    assert refused.value.messages == [
        "Chafing dish: the stock has 2 fewer than this bill takes out. Add them in Stock first, as "
        "found in a count."
    ]
    assert (till.bills(booking), till.owned([dish])) == ([], [10])

    till.add_to_stock(dish, 2)
    till.bill(booking)
    assert till.owned([dish]) == [0]


# ---------------------------------------------------------------------------
# What making it does


def test_bill_10_what_is_open_is_charged_and_leaves_the_stock(till, booking, dish):
    till.came_back(booking, dish.name, broken=1)

    till.bill(booking)

    assert till.gone(booking) == {}
    assert till.charged(booking) == {(dish.name, "missing"): 2, (dish.name, "broken"): 2}
    # One change of the count for the item, with why and for which booking.
    assert till.counts_of_item(dish)[1:] == [("charged", -4, f"Booking {booking.number}")]
    assert till.owned([dish]) == [96]
    till.assert_everything_agrees()


def test_bill_10_a_recovered_piece_is_not_charged(till, booking, dish):
    till.came_back(booking, dish.name, whole=3)

    bill, _now = till.bill(booking)

    assert [line for line in till.lines(bill) if line[0] in ("missing", "broken")] == [
        ("broken", dish.name, 1, 3200, 3200)
    ]
    assert till.owned([dish]) == [99]


def test_bill_10_nothing_gone_means_no_change_of_a_count(till, whole, dish):
    till.bill(whole)

    assert till.counts_of_item(dish)[1:] == []


def test_bill_11_nothing_that_changes_later_changes_a_bill(till, booking, dish):
    bill, _now = till.bill(booking)
    lines, total = till.lines(bill), till.total(bill)
    words = (bill.customer, bill.event, bill.first_day, bill.last_day, bill.venue)

    changes = {"name": "Steel dish", "rent": Decimal(999), "purchase_price": Decimal(9999)}
    edit_item(till.business, dish.pk, till.person, changes=changes)
    right = CustomerFactory(business=till.business, name="Another Name")
    put_together(till.business, booking.customer.pk, right.pk, till.person, now=NOW)

    kept = find_bill(*till.place, bill.pk)
    assert till.saved(booking).customer == right
    assert (kept.customer, kept.event, kept.first_day, kept.last_day, kept.venue) == words
    assert (till.lines(kept), till.total(kept)) == (lines, total)
    assert words[0] != "Another Name"


def test_bill_11_postgresql_refuses_a_line_that_does_not_add_up():
    with pytest.raises(IntegrityError, match="adds_up"), transaction.atomic():
        FinalBillLineFactory(pieces=12, price=Decimal(180), amount=Decimal(2161))
    with pytest.raises(IntegrityError, match="adds_up"), transaction.atomic():
        FinalBillLineFactory(kind=LineKind.CHARGE)


def test_adr_0024_a_saved_bill_and_its_lines_are_never_changed_or_deleted(till, whole):
    bill, _now = till.bill(whole)
    bills = FinalBill.objects.for_business(till.business).for_branch(till.branch).counted()

    for change in (
        lambda: bill.save(),
        lambda: bill.save(update_fields=["discount"]),
        lambda: bills.update(discount=5),
        lambda: bill.delete(),
        lambda: bills.delete(),
    ):
        with pytest.raises(TypeError, match="never"), transaction.atomic():
            change()
    line = FinalBillLineFactory(branch=till.branch, bill=bill, place=99)
    with pytest.raises(TypeError):
        line.save()


# ---------------------------------------------------------------------------
# Its number


def test_bill_12_the_number_is_the_financial_year_and_a_count_from_1(till, dish):
    numbers = [till.bill(till.back({dish: 1}))[0].number for _ in range(3)]

    assert numbers == ["26-27/0001", "26-27/0002", "26-27/0003"]


@pytest.mark.parametrize(
    ("day", "year"), [((2027, 3, 31), 2026), ((2027, 4, 1), 2027), ((2026, 12, 12), 2026)]
)
def test_bill_12_a_financial_year_goes_from_april_to_march(day, year):
    assert financial_year_of(datetime(*day, tzinfo=UTC).date()) == year


def test_bill_12_each_year_starts_at_1_and_the_day_is_the_one_in_india(till, dish):
    till.bill(till.back({dish: 1}))
    # In India it is 1 April already, half past midnight.
    after_midnight = datetime(2027, 3, 31, 19, tzinfo=UTC)
    before_midnight = datetime(2027, 3, 31, 18, tzinfo=UTC)

    new, _now = till.bill(till.back({dish: 1}), now=after_midnight)
    old, _now = till.bill(till.back({dish: 1}), now=before_midnight)

    assert (new.number, new.day.isoformat()) == ("27-28/0001", "2027-04-01")
    assert (old.number, old.day.isoformat()) == ("26-27/0002", "2027-03-31")


def test_bill_12_each_branch_counts_its_own(till, dish):
    till.bill(till.back({dish: 1}))
    other = Till()

    bill, _now = other.bill(other.back({other.item(5): 1}))

    assert bill.number == "26-27/0001"


def test_bill_12_a_save_that_fails_uses_no_number(till, dish, monkeypatch):
    till.bill(till.back({dish: 1}))
    booking = till.back({dish: 1})

    def fails(*args, **kwargs):
        raise RuntimeError("The laptop slept.")

    monkeypatch.setattr("apps.bills.services.is_billed", fails)
    with pytest.raises(RuntimeError), transaction.atomic():
        till.bill(booking)
    monkeypatch.undo()
    assert till.bills(booking) == []

    assert till.bill(booking)[0].number == "26-27/0002"


def test_bill_12_postgresql_refuses_a_number_twice_or_in_another_shape(till, whole):
    bill, _now = till.bill(whole)

    with pytest.raises(IntegrityError, match="number_once"), transaction.atomic():
        FinalBillFactory(branch=till.branch, number=bill.number)
    with pytest.raises(IntegrityError, match="number_shape"), transaction.atomic():
        FinalBillFactory(branch=till.branch, number="Bill 1")


# Sent twice


def test_bill_7_the_same_form_sent_twice_makes_one_bill_and_uses_one_number(till, booking, dish):
    key, seen = uuid.uuid7(), till.draft(booking).mark

    first, made_now = till.bill(booking, key=key, seen=seen)
    again, made_again = till.bill(booking, key=key, seen=seen)

    assert (made_now, made_again) == (True, False)
    assert again == first
    assert till.owned([dish]) == [96]
    assert till.bill(till.back({dish: 1}))[0].number == "26-27/0002"


def test_a_key_of_another_booking_or_one_typed_by_hand_makes_nothing(till, dish):
    first, other = till.back({dish: 1}), till.back({dish: 1})
    bill, _now = till.bill(first)

    for key in (bill.pk, uuid.uuid4()):
        with pytest.raises(Http404), transaction.atomic():
            till.bill(other, key=key)
    assert status_of(till, other) == Status.BACK
    assert till.bill(other)[0].number == "26-27/0002"


def test_bus_5_another_business_finds_neither_the_booking_nor_the_bill(till, whole):
    bill, _now = till.bill(whole)
    other = Till()

    with pytest.raises(Http404):
        other.bill(whole, seen="")
    with pytest.raises(Http404):
        other.cancel_bill(bill)
    with pytest.raises(Http404):
        find_bill(*other.place, bill.pk)


def test_a_booking_that_was_moved_to_back_by_hand_can_be_billed(till, dish):
    """With no count, nothing is known to be gone."""
    booking = move_to(till.booked({dish: 40}), Status.BACK, NOW)

    bill, _now = till.bill(booking)

    assert till.total(bill) == 10000


def test_the_draft_reads_the_charges_of_everybody_beside_those_typed(till, whole):
    till.charge(whole, transport=1500)

    draft = draft_of(*till.place, whole, charges={Charge.WASHING: Decimal(400)})

    assert draft.sums.charges == 1900
