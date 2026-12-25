"""A load comes back and is counted, and what is gone from it comes back later
(docs/rules/godown.md, The return check, Missing and broken; AVAIL-6; BORROW-4).

It is Saturday 12 December 2026, 10 in the morning, unless a test says otherwise. The load of these
tests left on Friday, and is due back on Monday.
"""

import random
import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bookings.models import Status, StatusChange
from apps.bookings.selectors import left_short, look_at_bookings, short_beside
from apps.bookings.services import Edit, LoadChanged, PiecesShort
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to
from apps.godown.models import GonePieces, ReturnCheck, ReturnLine
from apps.godown.selectors import (
    Counted,
    all_gone,
    gone_of,
    load_to_count,
    price_of_borrowed,
    times_given_back,
    to_give_back,
    why_no_count,
)
from apps.godown.services import (
    CountedMeanwhile,
    check_return,
    set_borrowed_price,
    undo_give_back,
)
from apps.godown.tests.conftest import Yard, name_of
from apps.godown.tests.factories import GonePiecesFactory, GoneStepFactory, ReturnLineFactory
from apps.stock.availability import standing_on
from apps.stock.holds import HoldKind, holds_of
from apps.stock.services import edit_item

FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
    "cost": Decimal("1500.00"),
}
LEFT, DUE_BACK = at(11, 14), at(14, 11)


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Dish", purchase_price=Decimal("3200.00"))


@pytest.fixture
def tray(yard):
    return yard.item(50, name="Tray", purchase_price=None)


@pytest.fixture
def out(yard, dish, tray):
    """Everything of it is out: 8 dishes, 30 trays and 3 fountains."""
    return went_out(yard, {dish: 8, tray: 30}, borrowed={uuid.uuid7(): FOUNTAIN})


def went_out(yard, pieces, **more):
    booking = yard.trip(pieces, LEFT, DUE_BACK, now=at(11, 9), **more)
    yard.leaves(booking, now=LEFT)
    return booking


def held(yard, item, now=NOW):
    return [(hold.kind, hold.pieces) for hold in holds_of(*yard.place, [item], now)[item.pk]]


def refusal(refused):
    return refused.value.messages[0]


def set_price(yard, item, price):
    return edit_item(yard.business, item.pk, yard.person, changes={"purchase_price": price})


# ---------------------------------------------------------------------------
# The count


def test_godown_15_everything_back_makes_it_back_and_every_piece_available(yard, dish, out):
    assert held(yard, dish) == [(HoldKind.OUT, 8)]

    check, saved_now = yard.counted(out, now=at(12, 11))

    assert saved_now
    assert (check.made_by, check.made_at, check.replaced_at) == (yard.person, at(12, 11), None)
    assert yard.saved(out).status == Status.BACK
    changes = StatusChange.objects.for_business(yard.business).filter(booking=out)
    last = changes.order_by("-made_at").first()
    assert (last.status, last.made_by, last.made_at) == (Status.BACK, yard.person, at(12, 11))
    assert held(yard, dish) == []
    assert yard.gone(out) == {}
    # The lines keep what went out, and the stock keeps its count.
    assert yard.parts(out)["Dish"] == (8, 8)
    assert yard.owned([dish]) == [20]
    yard.assert_everything_agrees(at(12, 11))


def test_godown_15_and_avail_6_missing_and_broken_pieces_are_held_with_no_end(yard, dish, out):
    yard.counted(out, {"Dish": (6, 1)})

    assert yard.gone(out) == {("Dish", "missing"): 2, ("Dish", "broken"): 1}
    holds = holds_of(*yard.place, [dish], NOW)[dish.pk]
    assert [(hold.kind, hold.pieces, hold.starts, hold.ends) for hold in holds] == [
        (HoldKind.MISSING, 2, NOW, None),
        (HoldKind.BROKEN, 1, NOW, None),
    ]
    assert {(hold.number, hold.customer) for hold in holds} == {(out.number, yard.customer.name)}
    # Also two years from now, and nobody can promise them.
    for day in (on(12), on(700)):
        standing = standing_on(20, holds, day, NOW)
        assert (standing.gone, standing.available) == (3, 17)
    with pytest.raises(PiecesShort):
        yard.booked({dish: 18}, day=30)
    yard.booked({dish: 17}, day=30)
    # Still ours: they leave the stock with the final bill.
    assert yard.owned([dish]) == [20]
    yard.assert_everything_agrees()


def test_godown_12_every_line_is_kept_as_it_was_counted(yard, out):
    check, _now = yard.counted(out, {"Dish": (6, 1), "Fountain": (3, 2)})

    rows = ReturnLine.objects.for_business(yard.business).filter(count=check)
    assert {name_of(row.part): (row.sent, row.back, row.broken) for row in rows} == {
        "Dish": (8, 6, 1),
        "Tray": (30, 30, 0),
        "Fountain": (3, 3, 2),
    }


def test_godown_13_a_count_of_some_lines_is_not_saved(yard, out):
    counts = yard.counts(out)
    counts.popitem()

    with pytest.raises(LoadChanged):
        yard.counted(out, counts=counts)

    assert yard.saved(out).status == Status.OUT
    assert yard.last_check(out) is None


def test_godown_13_postgresql_refuses_more_back_than_went_out(yard):
    for wrong in ({"back": 13}, {"back": 5, "broken": 6}):
        with pytest.raises(IntegrityError), transaction.atomic():
            ReturnLineFactory(sent=12, **wrong)


def test_godown_4_the_count_follows_the_loading_sheet(yard, out):
    load = load_to_count(*yard.place, yard.saved(out))

    assert [name_of(part) for part in load.parts] == ["Dish", "Tray", "Fountain"]


def test_godown_11_it_counts_all_that_left_together_and_waits_for_a_second_trip(yard, dish, out):
    yard.change(out, pieces={dish.pk: Edit(8, 10)})

    with pytest.raises(ValidationError) as refused:
        yard.counted(out)

    assert "still wait for a second trip" in refusal(refused)
    assert yard.saved(out).status == Status.OUT
    yard.leaves(out)
    yard.counted(out, {"Dish": (9, 0)})
    assert yard.gone(out) == {("Dish", "missing"): 1}
    yard.assert_everything_agrees()


def test_godown_11_a_line_that_never_left_is_not_counted(yard, dish, tray):
    booking = yard.trip({dish: 8, tray: 5}, LEFT, DUE_BACK, now=at(11, 9))
    yard.leaves(booking, {"Tray": 0}, now=LEFT)

    load = load_to_count(*yard.place, yard.saved(booking))

    assert [name_of(part) for part in load.parts] == ["Dish"]


@pytest.mark.parametrize(
    "status", [Status.ESTIMATE, Status.BOOKED, Status.CANCELLED, Status.BILLED]
)
def test_godown_17_only_what_is_out_or_back_can_be_counted(yard, dish, status):
    booking = yard.make({dish: 4})
    if status == Status.CANCELLED:
        yard.cancel(booking)
    elif status != Status.ESTIMATE:
        yard.book(booking)
    if status == Status.BILLED:
        yard.leaves(booking)
        yard.counted(booking)
        move_to(booking, Status.BILLED, NOW)

    with pytest.raises(ValidationError) as refused:
        yard.counted(booking)

    assert "so it cannot be counted" in refusal(refused)


def test_the_same_count_sent_twice_is_saved_once(yard, out):
    key = uuid.uuid7()
    check, _now = yard.counted(out, {"Dish": (6, 0)}, key=key)

    again, saved_now = yard.counted(out, {"Dish": (6, 0)}, key=key, after="")

    assert (again, saved_now) == (check, False)
    assert len(ReturnCheck.objects.for_business(yard.business)) == 1
    yard.assert_everything_agrees()


def test_a_load_that_changed_after_its_page_opened_is_counted_again(yard, dish, out):
    counts = yard.counts(out)
    yard.change(out, pieces={dish.pk: Edit(8, 10)})
    yard.leaves(out)

    with pytest.raises(LoadChanged):
        yard.counted(out, counts=counts)

    assert yard.saved(out).status == Status.OUT


def test_a_count_after_somebody_elses_is_not_saved_unseen(yard, out):
    yard.counted(out, {"Dish": (6, 0)}, now=at(12, 11))

    with pytest.raises(CountedMeanwhile) as refused:
        yard.counted(out, after="")

    who = yard.person.shown_name()
    assert refusal(refused).startswith(f"{who} counted it meanwhile, at 11:00 AM,")
    assert yard.gone(out) == {("Dish", "missing"): 2}


def test_a_count_after_one_that_never_was_is_refused_with_a_word(yard, out):
    """No page of ours sends this."""
    with pytest.raises(LoadChanged):
        yard.counted(out, after="x")

    assert yard.saved(out).status == Status.OUT


def test_a_booking_of_another_business_is_not_found(yard, out):
    elsewhere = Yard()
    yard.counted(out, {"Dish": (6, 0), "Fountain": (3, 0)})
    row = yard.missing_row(out, "Dish")
    (step,), _now = yard.came_back(out, "Dish", whole=1)
    given, _now = yard.give_back(out, "Fountain", 1)
    fountain = yard.borrowed(out, "Fountain")

    for act in (
        lambda: check_return(*elsewhere.place, out.pk, uuid.uuid7(), elsewhere.person, counts={}),
        lambda: elsewhere.came_back(out, "Dish", whole=1, row=row),
        lambda: elsewhere.undo_came_back(step),
        lambda: undo_give_back(*elsewhere.place, given.pk, elsewhere.person),
        lambda: set_borrowed_price(*elsewhere.place, fountain.pk, yard.person, price=Decimal(9)),
    ):
        with pytest.raises(Http404):
            act()
    yard.assert_everything_agrees()


def test_avail_4_and_avail_14_a_load_that_came_early_is_free_at_once(yard, dish):
    """Its trip goes on until Monday, and nobody waits for that."""
    early = went_out(yard, {dish: 20})
    with pytest.raises(PiecesShort):
        yard.trip({dish: 20}, at(12, 14), at(13, 11))

    yard.counted(early)

    assert yard.trip({dish: 20}, at(12, 14), at(13, 11)).status == Status.BOOKED


def test_avail_20_once_it_is_counted_the_hand_over_is_gone(yard, dish):
    first = went_out(yard, {dish: 20})
    second = yard.trip({dish: 15}, at(14, 14), at(16, 11))
    assert [load.pieces for load in yard.look(second).comes_from] == [15]

    yard.counted(first)

    assert yard.look(second).comes_from == []
    assert yard.short(second) == {}


def test_avail_17_and_18_missing_pieces_are_no_hand_over_and_leave_the_next_one_short(yard, dish):
    first = went_out(yard, {dish: 20})
    second = yard.trip({dish: 15}, at(14, 14), at(16, 11))
    before = short_beside(*yard.place, first, NOW)

    yard.counted(first, {"Dish": (12, 0)})

    look = yard.look(second)
    assert look.comes_from == []
    assert yard.short(second) == {"Dish": 3}
    (left,) = left_short(*yard.place, first, NOW, before=before)
    assert (left.booking, left.pieces) == (second, 3)


# ---------------------------------------------------------------------------
# The price of that day


def test_godown_16_each_row_keeps_the_purchase_price_of_that_day(yard, dish, out):
    yard.counted(out, {"Dish": (6, 1)})
    set_price(yard, dish, Decimal("4000.00"))

    gone = gone_of(*yard.place, out, with_prices=True)

    assert [(one.kind, one.price, one.amount) for one in gone.rows] == [
        ("missing", Decimal("3200.00"), Decimal("6400.00")),
        ("broken", Decimal("3200.00"), Decimal("3200.00")),
    ]
    assert (gone.amount, gone.names_with_no_price) == (Decimal("9600.00"), [])


def test_godown_16_and_22_with_no_price_that_day_the_one_set_later_counts(yard, tray, out):
    yard.counted(out, {"Tray": (28, 1), "Dish": (7, 0)})

    gone = gone_of(*yard.place, out, with_prices=True)

    # Never read as 0: the item is named, once.
    assert gone.names_with_no_price == ["Tray"]
    assert gone.amount == Decimal("3200.00")
    set_price(yard, tray, Decimal("90.00"))
    gone = gone_of(*yard.place, out, with_prices=True)
    assert gone.names_with_no_price == []
    assert gone.amount == Decimal("3200.00") + 3 * 90


def test_godown_23_a_borrowed_piece_has_the_price_a_person_typed(yard, out):
    yard.counted(out, {"Fountain": (1, 1)})
    fountain = yard.borrowed(out, "Fountain")
    gone = gone_of(*yard.place, out, with_prices=True)
    # Not its rent, and not what it cost us to borrow.
    assert [(one.pieces, one.price) for one in gone.rows] == [(2, None), (1, None)]
    assert gone.names_with_no_price == ["Fountain, borrowed"]

    for price, is_new in (("9000", True), ("9000", False), ("8500.50", True)):
        found = set_borrowed_price(
            *yard.place, fountain.pk, yard.person, price=Decimal(price), now=NOW
        )
        assert found == (fountain, is_new)

    assert price_of_borrowed(*yard.place, fountain) == Decimal("8500.50")
    gone = gone_of(*yard.place, out, with_prices=True)
    assert (gone.amount, gone.names_with_no_price) == (Decimal("25501.50"), [])


def test_godown_23_it_is_typed_from_the_return_check_until_the_bill(yard, out):
    fountain = yard.borrowed(out, "Fountain")

    def type_it():
        return set_borrowed_price(*yard.place, fountain.pk, yard.person, price=Decimal(9000))

    with pytest.raises(ValidationError, match="It is Out now"):
        type_it()
    yard.counted(out, {"Fountain": (1, 0)})
    assert type_it()[1]
    move_to(yard.saved(out), Status.BILLED, NOW)
    with pytest.raises(ValidationError, match="It is Billed now"):
        type_it()


def test_borrow_2_a_borrowed_piece_that_is_gone_holds_nothing_of_the_stock(yard, dish, out):
    yard.counted(out, {"Fountain": (0, 0)})

    assert held(yard, dish) == []
    assert yard.gone(out) == {("Fountain", "missing"): 3}


def test_role_18_with_no_money_no_price_is_read(yard, out, django_assert_num_queries):
    yard.counted(out, {"Dish": (6, 0)})

    with django_assert_num_queries(1):
        (one,) = gone_of(*yard.place, out).rows

    assert (one.price, one.amount) == (None, None)
    assert "price" in one.row.get_deferred_fields()
    assert "purchase_price" in one.row.line.item.get_deferred_fields()


def test_postgresql_never_keeps_a_price_of_a_borrowed_piece(yard, out):
    fountain = yard.borrowed(out, "Fountain")
    with pytest.raises(IntegrityError), transaction.atomic():
        GonePiecesFactory(branch=yard.branch, line=None, borrowed=fountain)


# ---------------------------------------------------------------------------
# Counted again


def test_godown_17_a_new_count_takes_the_place_of_the_first_which_is_kept(yard, dish, out):
    first, _now = yard.counted(out, {"Dish": (6, 1)})
    set_price(yard, dish, Decimal("4000.00"))

    second, _now = yard.counted(out, {"Dish": (7, 0)}, now=at(12, 12))

    first.refresh_from_db()
    assert (first.replaced_at, second.replaced_at) == (at(12, 12), None)
    assert yard.last_check(out) == second
    assert yard.last_check(out).is_again
    assert yard.gone(out) == {("Dish", "missing"): 1}
    assert held(yard, dish, at(12, 12)) == [(HoldKind.MISSING, 1)]
    # The first count is there as it was, and the new one has the price of its own day.
    kept = GonePieces.objects.for_business(yard.business).filter(count=first)
    assert sorted((row.kind, row.pieces, row.price) for row in kept) == [
        ("broken", 1, Decimal("3200.00")),
        ("missing", 2, Decimal("3200.00")),
    ]
    assert gone_of(*yard.place, out, with_prices=True).amount == Decimal("4000.00")
    # It was Back already, so that is no new step.
    changes = StatusChange.objects.for_business(yard.business).filter(booking=out)
    assert changes.filter(status=Status.BACK).count() == 1
    yard.assert_everything_agrees(at(12, 12))


def test_godown_17_not_while_a_piece_of_it_is_marked_as_come_back(yard, out):
    yard.counted(out, {"Dish": (6, 0)})
    (step,), _now = yard.came_back(out, "Dish", whole=1)

    with pytest.raises(ValidationError) as refused:
        yard.counted(out)

    assert "marked as come back" in refusal(refused)
    yard.undo_came_back(step)
    assert yard.counted(out)[1]
    assert yard.gone(out) == {}
    yard.assert_everything_agrees()


def test_godown_17_a_new_count_never_loses_a_borrowed_piece_that_its_owner_has(yard, out):
    yard.counted(out)
    given, _now = yard.give_back(out, "Fountain", 2)

    for wrong in ((1, 0), (3, 2)):
        with pytest.raises(ValidationError) as refused:
            yard.counted(out, {"Fountain": wrong})
        assert refusal(refused).startswith("Fountain: 2 went back to their owner already")
    yard.counted(out, {"Fountain": (3, 1)})
    assert yard.owed(out) == {}
    undo_give_back(*yard.place, given.pk, yard.person)
    yard.counted(out, {"Fountain": (1, 0)})
    assert yard.owed(out) == {"Fountain": 1}
    yard.assert_everything_agrees()


def test_godown_9_after_the_count_mark_out_cannot_be_undone(yard, out):
    yard.counted(out)

    with pytest.raises(ValidationError) as refused:
        yard.undo(out)

    assert refusal(refused) == "It is Back now, so this cannot be undone any more."


# ---------------------------------------------------------------------------
# Missing pieces that come back


def test_godown_18_and_19_whole_ones_are_recovered_and_available_again(yard, dish, out):
    yard.counted(out, {"Dish": (3, 0)})

    steps, saved_now = yard.came_back(out, "Dish", whole=2, now=at(13, 9))

    assert saved_now
    assert [(one.step, one.pieces, one.made_by, one.made_at) for one in steps] == [
        ("came_back_whole", 2, yard.person, at(13, 9))
    ]
    assert yard.gone(out) == {("Dish", "missing"): 3}
    assert held(yard, dish) == [(HoldKind.MISSING, 3)]
    assert yard.owned([dish]) == [20]
    yard.assert_everything_agrees()
    yard.came_back(out, "Dish", whole=3)
    assert yard.gone(out) == {}
    assert held(yard, dish) == []
    assert yard.saved(out).status == Status.BACK
    yard.assert_everything_agrees()


def test_godown_19_broken_ones_become_broken_at_the_same_price(yard, dish, out):
    yard.counted(out, {"Dish": (4, 1)})
    set_price(yard, dish, Decimal("4000.00"))

    yard.came_back(out, "Dish", whole=1, broken=2)

    # They stand with the one that the count found broken.
    gone = gone_of(*yard.place, out, with_prices=True)
    assert [(one.kind, one.pieces, one.price) for one in gone.rows] == [
        ("missing", 1, Decimal("3200.00")),
        ("broken", 3, Decimal("3200.00")),
    ]
    assert (
        held(yard, dish) == [(HoldKind.MISSING, 1), (HoldKind.BROKEN, 3)]
        or sum(pieces for kind, pieces in held(yard, dish) if kind == HoldKind.BROKEN) == 3
    )
    yard.assert_everything_agrees()


def test_godown_19_never_more_than_are_missing(yard, out):
    yard.counted(out, {"Dish": (6, 0)})
    row = yard.missing_row(out, "Dish")

    for whole, broken, said in (
        (3, 0, "Only 2 missing."),
        (2, 1, "Only 2 missing."),
        (0, 0, "Type at least one piece."),
    ):
        with pytest.raises(ValidationError) as refused:
            yard.came_back(out, "Dish", whole=whole, broken=broken)
        assert refusal(refused) == said
    yard.came_back(out, "Dish", whole=2)
    with pytest.raises(ValidationError) as refused:
        yard.came_back(out, "Dish", whole=1, row=row)
    assert refusal(refused) == "None of these is missing any more."
    yard.assert_everything_agrees()


def test_godown_19_nothing_comes_back_on_a_row_that_was_broken_or_counted_again(yard, out):
    yard.counted(out, {"Dish": (6, 2), "Tray": (30, 1)})
    old = yard.missing_row(out, "Dish")
    broken = GonePieces.objects.for_business(yard.business).get(line__item__name="Tray")

    with pytest.raises(ValidationError):
        yard.came_back(out, "Tray", whole=1, row=broken)
    yard.counted(out, {"Dish": (5, 0)})
    with pytest.raises(ValidationError) as refused:
        yard.came_back(out, "Dish", whole=1, row=old)

    assert "counted again meanwhile" in refusal(refused)
    assert yard.gone(out) == {("Dish", "missing"): 3}


def test_the_same_form_sent_twice_marks_the_pieces_once(yard, out):
    yard.counted(out, {"Dish": (4, 0), "Tray": (20, 0)})
    key = uuid.uuid7()
    steps, _now = yard.came_back(out, "Dish", whole=1, broken=1, key=key)

    again, saved_now = yard.came_back(out, "Dish", whole=1, broken=1, key=key)

    assert (again, saved_now) == (steps, False)
    assert yard.gone(out)["Dish", "missing"] == 2
    # A key that is used on another line is nobody's.
    with pytest.raises(Http404):
        yard.came_back(out, "Tray", whole=1, key=key)
    yard.assert_everything_agrees()


def test_godown_19_a_key_of_another_business_or_no_key_of_ours_is_not_found(yard, out):
    """PostgreSQL refused it with words of its own, and the page showed them."""
    yard.counted(out, {"Dish": (4, 0)})

    for wrong in (GoneStepFactory().send_key, uuid.uuid4()):
        with pytest.raises(Http404):
            yard.came_back(out, "Dish", whole=1, key=wrong)

    assert yard.times_back(out) == []


def test_godown_24_a_wrong_tap_is_undone_and_both_steps_are_kept(yard, dish, out):
    yard.counted(out, {"Dish": (4, 1)})
    yard.came_back(out, "Dish", whole=1)
    steps, _now = yard.came_back(out, "Dish", whole=1, broken=1)
    assert yard.gone(out) == {("Dish", "missing"): 1, ("Dish", "broken"): 2}

    undone, done_now = yard.undo_came_back(steps[1], now=at(12, 12))

    # What one form saved goes together, and what came before it stays.
    assert done_now
    assert [(one.undone_by, one.undone_at) for one in undone] == [(yard.person, at(12, 12))] * 2
    assert yard.gone(out) == {("Dish", "missing"): 3, ("Dish", "broken"): 1}
    assert [one.pieces for one in yard.times_back(out)] == [{"whole": 1, "broken": 0}]
    assert not yard.undo_came_back(steps[0])[1]
    yard.assert_everything_agrees()


def test_godown_24_and_avail_15_an_undo_that_leaves_another_short_is_never_refused(yard, dish, out):
    yard.counted(out, {"Dish": (0, 0)})
    (step,), _now = yard.came_back(out, "Dish", whole=8)
    other = yard.booked({dish: 20})
    before = short_beside(*yard.place, out, NOW)

    assert yard.undo_came_back(step)[1]

    assert yard.short(other) == {"Dish": 8}
    assert [one.pieces for one in left_short(*yard.place, out, NOW, before=before)] == [8]


def test_godown_24_pieces_that_went_out_again_really_came_back(yard, out, dish):
    yard.counted(out, {"Dish": (4, 0)})
    (first,), _now = yard.came_back(out, "Dish", whole=1)
    (second,), _now = yard.came_back(out, "Dish", whole=3)
    # 18 of the 20 are out again, so 2 are in the godown.
    yard.leaves(yard.booked({dish: 18}))

    with pytest.raises(ValidationError) as refused:
        yard.undo_came_back(second)

    assert refusal(refused) == "Only 2 of them are in the godown now, so this cannot be undone."
    assert yard.gone(out) == {}
    # The one of the other time can still be a wrong tap.
    assert yard.undo_came_back(first)[1]
    assert yard.gone(out) == {("Dish", "missing"): 1}
    yard.assert_everything_agrees()


def test_godown_24_once_the_pieces_are_in_the_godown_again_it_can_be_undone(yard, out, dish):
    yard.counted(out, {"Dish": (6, 0)})
    (step,), _now = yard.came_back(out, "Dish", whole=2)
    other = yard.booked({dish: 20})
    yard.leaves(other)
    with pytest.raises(ValidationError):
        yard.undo_came_back(step)

    yard.counted(other)

    assert yard.undo_came_back(step)[1]
    assert yard.gone(out) == {("Dish", "missing"): 2}
    yard.assert_everything_agrees()


def test_godown_24_one_that_came_back_broken_can_always_be_missing_again(yard, out, dish):
    """It was never in the godown to load. Nor does our stock say anything of a borrowed piece."""
    yard.counted(out, {"Dish": (6, 0), "Fountain": (1, 0)})
    (broken,), _now = yard.came_back(out, "Dish", broken=2)
    (fountains,), _now = yard.came_back(out, "Fountain", whole=2)
    yard.leaves(yard.booked({dish: 18}))

    assert yard.undo_came_back(broken)[1]
    assert yard.undo_came_back(fountains)[1]

    assert yard.gone(out) == {("Dish", "missing"): 2, ("Fountain", "missing"): 2}
    yard.assert_everything_agrees()


def test_godown_20_and_24_after_the_final_bill_nothing_of_it_changes(yard, out):
    yard.counted(out, {"Dish": (4, 0)})
    row = yard.missing_row(out, "Dish")
    (step,), _now = yard.came_back(out, "Dish", whole=1)
    move_to(yard.saved(out), Status.BILLED, NOW)

    for act in (
        lambda: yard.came_back(out, "Dish", whole=1, row=row),
        lambda: yard.undo_came_back(step),
    ):
        with pytest.raises(ValidationError) as refused:
            act()
        assert refusal(refused) == "It is Billed now, so this cannot be changed."


def test_the_list_of_the_godown_has_every_booking_the_first_counted_first(yard, dish, tray, out):
    other = went_out(yard, {dish: 5})
    yard.counted(other, {"Dish": (4, 0)}, now=at(12, 8))
    yard.counted(out, {"Tray": (29, 1), "Dish": (7, 0), "Fountain": (3, 1)}, now=at(12, 9))
    elsewhere = Yard()
    theirs = went_out(elsewhere, {elsewhere.item(name="Theirs"): 3})
    elsewhere.counted(theirs, {"Theirs": (1, 0)})

    found = all_gone(*yard.place)

    assert [(one.booking, one.name, one.kind, one.pieces) for one in found] == [
        (other, "Dish", "missing", 1),
        (out, "Dish", "missing", 1),
        (out, "Tray", "missing", 1),
        (out, "Tray", "broken", 1),
        (out, "Fountain", "broken", 1),
    ]


# ---------------------------------------------------------------------------
# Borrowed items go back to their owner


def test_borrow_4_pieces_are_given_back_in_parts_with_who_and_when(yard, out):
    assert to_give_back(*yard.place) == []
    yard.counted(out)
    assert yard.owed(out) == {"Fountain": 3}

    given, saved_now = yard.give_back(out, "Fountain", 2, now=at(13, 9))

    assert saved_now
    assert (given.pieces, given.made_by, given.made_at) == (2, yard.person, at(13, 9))
    assert yard.owed(out) == {"Fountain": 1}
    with pytest.raises(ValidationError) as refused:
        yard.give_back(out, "Fountain", 2)
    assert refusal(refused) == "Only 1 left to give back."
    yard.give_back(out, "Fountain", 1, now=at(13, 10))
    assert yard.owed(out) == {}
    with pytest.raises(ValidationError) as refused:
        yard.give_back(out, "Fountain", 1)
    assert refusal(refused) == "None is left to give back."
    assert [one.pieces for one in times_given_back(*yard.place, out)] == [2, 1]
    yard.assert_everything_agrees()


def test_borrow_4_each_borrowed_item_of_a_booking_waits_for_its_own_pieces_only(yard, dish):
    arch = {**FOUNTAIN, "name": "Arch", "pieces": 5}
    booking = went_out(yard, {dish: 1}, borrowed={uuid.uuid7(): FOUNTAIN, uuid.uuid7(): arch})
    yard.counted(booking)
    assert yard.owed(booking) == {"Fountain": 3, "Arch": 5}

    for name, left in (("Fountain", 3), ("Arch", 5)):
        with pytest.raises(ValidationError) as refused:
            yard.give_back(booking, name, left + 1)
        assert refusal(refused) == f"Only {left} left to give back."
    yard.give_back(booking, "Fountain", 3)

    assert yard.owed(booking) == {"Arch": 5}
    yard.assert_everything_agrees()


def test_borrow_4_missing_and_broken_ones_are_not_waited_for_until_they_come_back(yard, out):
    yard.counted(out, {"Fountain": (2, 1)})
    assert yard.owed(out) == {"Fountain": 1}
    yard.give_back(out, "Fountain", 1)

    (step,), _now = yard.came_back(out, "Fountain", whole=1)
    assert yard.owed(out) == {"Fountain": 1}
    yard.give_back(out, "Fountain", 1)

    with pytest.raises(ValidationError) as refused:
        yard.undo_came_back(step)
    assert "went back to their owner already" in refusal(refused)
    yard.assert_everything_agrees()


def test_borrow_4_and_book_15_it_is_marked_also_after_the_final_bill(yard, out):
    with pytest.raises(ValidationError):
        yard.give_back(out, "Fountain", 1)
    yard.counted(out)
    move_to(yard.saved(out), Status.BILLED, NOW)

    assert yard.give_back(out, "Fountain", 3)[1]


def test_borrow_4_sent_twice_it_is_saved_once_and_a_wrong_tap_is_undone(yard, out):
    yard.counted(out)
    key = uuid.uuid7()
    given, _now = yard.give_back(out, "Fountain", 2, key=key)
    assert yard.give_back(out, "Fountain", 2, key=key) == (given, False)

    undone, done_now = undo_give_back(*yard.place, given.pk, yard.person, now=at(12, 12))

    assert done_now
    assert (undone.undone_by, undone.undone_at) == (yard.person, at(12, 12))
    assert yard.owed(out) == {"Fountain": 3}
    assert times_given_back(*yard.place, out) == []
    assert not undo_give_back(*yard.place, given.pk, yard.person)[1]


# ---------------------------------------------------------------------------
# The rows, and all of it together


def test_godown_17_postgresql_keeps_one_count_that_counts(yard, out):
    check, _now = yard.counted(out)

    with pytest.raises(IntegrityError), transaction.atomic():
        ReturnCheck(
            business=yard.business,
            branch=yard.branch,
            booking=out,
            made_by=yard.person,
            made_at=NOW,
        ).save()
    row = ReturnLine.objects.for_business(yard.business).filter(count=check).first()
    row.back = 0
    with pytest.raises(TypeError, match="written once"):
        row.save()


def test_any_mix_of_stories_leaves_the_stock_the_holds_and_the_open_rows_as_one_story(yard):
    """Loads are counted, counted again, come back later whole or broken, are undone and given back,
    by chance. After every step all of it is counted by hand from the rows."""
    pick = random.Random(24)  # noqa: S311
    items = [yard.item(100, name=f"Item {n}") for n in range(2)]
    bookings = [
        went_out(
            yard,
            {item: pick.randint(3, 9) for item in items},
            borrowed={uuid.uuid7(): FOUNTAIN},
        )
        for _ in range(2)
    ]
    done, refused = set(), 0

    def one_count(sent):
        back = pick.randint(max(sent - 3, 0), sent)
        return Counted(sent, back, pick.randint(0, min(back, 2)))

    def count(booking):
        counts = {key: one_count(one.sent) for key, one in yard.counts(booking).items()}
        yard.counted(booking, counts=counts)

    def come_back(booking):
        row = pick.choice(gone_of(*yard.place, booking).rows).row
        yard.came_back(booking, "", whole=pick.randint(0, 2), broken=pick.randint(0, 1), row=row)

    def undo(booking):
        yard.undo_came_back(pick.choice(yard.times_back(booking)).first)

    def give(booking):
        yard.give_back(booking, "Fountain", pick.randint(1, 2))

    def take_back(booking):
        given = pick.choice(times_given_back(*yard.place, booking))
        undo_give_back(*yard.place, given.pk, yard.person)

    for _ in range(70):
        booking = yard.saved(pick.choice(bookings))
        act = pick.choice([count, come_back, come_back, undo, give, take_back])
        try:
            act(booking)
            done.add(act.__name__)
        except ValidationError:
            refused += 1
        except IndexError:
            # Nothing there to act on.
            continue
        yard.assert_everything_agrees()
        assert yard.owned(items) == [100, 100]

    assert done == {"count", "come_back", "undo", "give", "take_back"}
    assert refused > 5


def test_avail_13_each_holder_says_what_it_has_and_a_broken_piece_comes_last(yard, dish):
    """An event that is over holds only its broken piece. During a call nobody has to open it."""
    over = yard.trip({dish: 8}, at(5, 9), at(7, 9), now=at(4))
    yard.leaves(over, now=at(5, 9))
    yard.counted(over, {"Dish": (8, 1)}, now=at(7, 10))
    two_loads = yard.trip({dish: 4}, at(12, 9), at(21, 11), now=at(11))
    yard.leaves(two_loads, now=at(12, 9))
    yard.change(two_loads, pieces={dish.pk: Edit(4, 6)})
    estimate = yard.make({dish: 14}, first_day=on(15))

    look = look_at_bookings(*yard.place, [estimate], NOW)[estimate.pk]

    (one,) = look.short_anyway
    assert (one.look.short_anyway, one.look.standing.owned) == (1, 20)
    for holders in (one.holders, one.holders_anyway):
        assert [(holder.number, holder.has) for holder in holders] == [
            (two_loads.number, "4 Out, 2 booked"),
            (over.number, "1 broken"),
        ]


def test_why_no_count_says_nothing_when_it_can_be_counted(yard, out):
    assert why_no_count(*yard.place, yard.saved(out)) == ""
    yard.counted(out)
    assert why_no_count(*yard.place, yard.saved(out)) == ""
