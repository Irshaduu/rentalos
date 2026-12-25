"""A load leaves the godown, and a wrong Mark Out is undone (docs/rules/godown.md, Out and A second
trip; docs/rules/availability.md).

It is Saturday 12 December 2026, 10 in the morning, unless a test says otherwise.
"""

import random
import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bookings.models import BookingChange, Status, StatusChange, What
from apps.bookings.selectors import booking_page, left_short, short_beside
from apps.bookings.services import Edit, LoadChanged, PiecesShort
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import move_to
from apps.godown.models import OutLine
from apps.godown.selectors import lines_of_out, more_than_there
from apps.godown.tests.conftest import Yard
from apps.godown.tests.factories import OutFactory, OutLineFactory
from apps.stock.availability import standing_on
from apps.stock.holds import HoldKind, holds_of
from apps.stock.selectors import look_at_count

FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
    "cost": Decimal("1500.00"),
}


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Dish", rent=Decimal("180.00"))


@pytest.fixture
def tray(yard):
    return yard.item(50, name="Tray", rent=Decimal("20.00"))


@pytest.fixture
def booking(yard, dish, tray):
    """Leaves at 2 in the afternoon, and is back on Monday at 11."""
    return yard.trip({dish: 8, tray: 30}, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})


def changes(yard, booking):
    rows = BookingChange.objects.for_business(yard.business).filter(booking=booking)
    return [
        (str(row.item or row.borrowed.name), row.was(), row.is_now(), row.made_at)
        for row in rows.order_by("made_at", "pk")
        if row.what == What.PIECES
    ]


def statuses(yard, booking):
    rows = StatusChange.objects.for_business(yard.business).filter(booking=booking)
    return [(row.status, row.made_by, row.made_at) for row in rows.order_by("made_at", "pk")][1:]


def held(yard, item, now=NOW):
    return holds_of(*yard.place, [item], now)[item.pk]


def more_than_the_stock(yard, *items):
    return [(one.item, one.pieces) for one in more_than_there(*yard.place, items, NOW)]


def booked_and_loaded(yard, out):
    return [(line.booked, line.loaded) for line in lines_of_out(*yard.place, out)]


# Out


def test_godown_6_a_booking_is_out_in_one_step_when_everything_loaded(yard, booking):
    out, done_now = yard.leaves(booking, now=at(12, 13))

    assert done_now
    assert yard.saved(booking).status == Status.OUT
    assert yard.parts(booking) == {"Dish": (8, 8), "Tray": (30, 30), "Fountain": (3, 3)}
    assert statuses(yard, booking) == [(Status.OUT, yard.person, at(12, 13))]
    assert (out.made_by, out.made_at, out.undone_at) == (yard.person, at(12, 13), None)
    assert booked_and_loaded(yard, out) == [(8, 8), (30, 30), (3, 3)]
    assert changes(yard, booking) == []
    yard.assert_everything_agrees()


def test_godown_7_the_booking_keeps_what_was_really_loaded(yard, booking):
    before = booking_page(*yard.place, booking.pk, now=NOW, with_money=True).money.rent

    out, _now = yard.leaves(booking, {"Dish": 6, "Tray": 33, "Fountain": 0})

    # The customer pays for what left: 2 dishes and 3 fountains less, and 3 trays more.
    after = booking_page(*yard.place, booking.pk, now=NOW, with_money=True)
    assert after.money.rent - before == -2 * 180 + 3 * 20 - 3 * 2500
    # What did not load at all is on the booking no more (BOOK-18), and nothing of it waits.
    assert after.borrowed == []
    assert yard.parts(booking) == {"Dish": (6, 6), "Tray": (33, 33), "Fountain": (0, 0)}
    assert yard.load(booking).parts == []
    assert booked_and_loaded(yard, out) == [(8, 6), (30, 33), (3, 0)]
    assert changes(yard, booking) == [
        ("Dish", 8, 6, NOW),
        ("Tray", 30, 33, NOW),
        ("Fountain", 3, 0, NOW),
    ]
    yard.assert_everything_agrees()


def test_godown_7_a_load_with_no_piece_is_no_load(yard, booking):
    with pytest.raises(ValidationError) as refused:
        yard.leaves(booking, {"Dish": 0, "Tray": 0, "Fountain": 0})

    assert refused.value.messages == ["Nothing is loaded. Type at least one piece that left."]
    assert yard.saved(booking).status == Status.BOOKED
    assert yard.parts(booking)["Dish"] == (8, 0)


def test_godown_7_and_avail_15_a_booking_that_more_pieces_leave_short_is_named(yard, dish):
    first = yard.trip({dish: 8}, at(12, 14), at(14, 11))
    other = yard.trip({dish: 12}, at(13, 14), at(15, 11))

    yard.leaves(first, {"Dish": 11})

    ((left),) = left_short(*yard.place, first, NOW, before={})
    assert (left.booking, left.pieces) == (other, 3)
    assert yard.short(other) == {"Dish": 3}


def test_godown_8_mark_out_is_never_refused_because_of_the_count(yard, dish):
    yard.leaves(yard.trip({dish: 15}, at(11, 14), at(14, 11), now=at(11, 9)), now=at(11, 14))
    second = yard.trip({dish: 5}, at(12, 14), at(14, 11))

    _out, done_now = yard.leaves(second, {"Dish": 9})

    # 20 owned and 24 out, so the count in Stock is wrong by 4.
    assert done_now
    assert more_than_the_stock(yard, dish) == [(dish, 4)]
    yard.assert_everything_agrees()


def test_godown_8_pieces_that_are_missing_or_broken_are_not_there_to_load_either(yard, dish):
    earlier = yard.trip({dish: 20}, at(12, 7), at(12, 9), now=at(12, 6))
    yard.leaves(earlier, now=at(12, 7))
    yard.counted(earlier, {"Dish": (17, 1)}, now=at(12, 9))
    booking = yard.trip({dish: 16}, at(12, 14), at(14, 11))

    # 20 owned, 3 missing and 1 broken, so 16 are there.
    yard.leaves(booking, {"Dish": 18})

    assert more_than_the_stock(yard, dish) == [(dish, 2)]


def test_godown_8_nothing_is_said_when_the_pieces_were_there(yard, dish):
    # All that is left, and as many are booked for later: those are still in the godown.
    yard.booked({dish: 10}, day=20)
    booking = yard.trip({dish: 20}, at(12, 14), at(14, 11))

    yard.leaves(booking)

    assert more_than_the_stock(yard, dish) == []


@pytest.mark.parametrize("status", [Status.ESTIMATE, Status.CANCELLED, Status.BACK, Status.BILLED])
def test_only_a_booking_that_waits_can_go_out(yard, dish, status):
    booking = yard.make({dish: 4})
    if status == Status.CANCELLED:
        yard.cancel(booking)
    elif status != Status.ESTIMATE:
        yard.book(booking)
        move_to(booking, status, NOW)

    with pytest.raises(ValidationError) as refused:
        yard.leaves(booking)

    assert "cannot be marked Out" in refused.value.messages[0]
    assert yard.outs(booking) == []


def test_a_second_tap_finds_the_load_that_left(yard, booking):
    mark = yard.load(booking).mark
    out, _now = yard.leaves(booking, {"Dish": 6}, mark=mark)

    again, done_now = yard.leaves(booking, mark=mark)

    assert (again, done_now) == (out, False)
    assert yard.parts(booking)["Dish"] == (6, 6)
    assert len(yard.outs(booking)) == 1


def test_a_load_that_changed_after_its_box_opened_is_looked_at_again(yard, dish, booking):
    mark = yard.load(booking).mark
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})

    with pytest.raises(LoadChanged):
        yard.leaves(booking, mark=mark)

    assert yard.saved(booking).status == Status.BOOKED
    # A second trip with the very same pieces is another load too.
    yard.leaves(booking)
    first = yard.load(booking).mark
    yard.change(booking, pieces={dish.pk: Edit(9, 18)})
    with pytest.raises(LoadChanged):
        yard.leaves(booking, mark=first)


def test_a_load_of_another_business_is_not_found(yard, booking):
    elsewhere = Yard()
    out, _now = yard.leaves(booking)

    with pytest.raises(Http404):
        elsewhere.leaves(booking, mark="any")
    with pytest.raises(Http404):
        elsewhere.undo(booking, out=out)


# What it holds


def test_avail_5_a_load_that_left_early_holds_from_the_moment_it_left(yard, dish):
    booking = yard.trip({dish: 8}, at(13, 14), at(15, 11))

    yard.leaves(booking, now=NOW)

    (hold,) = held(yard, dish)
    assert (hold.kind, hold.starts, hold.ends) == (HoldKind.OUT, NOW, at(15, 11))


def test_avail_4_a_load_that_is_not_counted_holds_that_day_and_then_with_no_end(yard, dish):
    booking = yard.trip({dish: 8}, at(12, 14), at(14, 11))
    yard.leaves(booking)

    assert held(yard, dish, at(14, 12))[0].ends == at(15)
    assert held(yard, dish, at(15, 0))[0].ends is None


def test_avail_9_what_waits_for_a_second_trip_counts_as_booked(yard, dish):
    booking = yard.trip({dish: 6}, at(12, 14), at(14, 11))
    yard.leaves(booking, now=at(12, 9))
    yard.change(booking, pieces={dish.pk: Edit(6, 8)})

    standing = standing_on(20, held(yard, dish), on(12), NOW)

    assert (standing.booked, standing.out, standing.available) == (2, 6, 12)
    yard.leaves(booking)
    standing = standing_on(20, held(yard, dish), on(12), NOW)
    assert (standing.booked, standing.out, standing.available) == (0, 8, 12)


def test_book_23_a_load_that_is_out_on_the_first_day_is_marked_at_once(yard, dish):
    """The event is today, or was before, and its loading is the next full hour."""
    booking = yard.make(
        {dish: 8},
        first_day=on(12),
        loading_at=at(12, 11),
        setup_at=at(12, 13),
        back_at=at(13, 11),
        booked=True,
    )

    yard.leaves(booking, now=at(12, 10, 5))

    (hold,) = held(yard, dish, at(12, 10, 5))
    assert (hold.kind, hold.starts) == (HoldKind.OUT, at(12, 10, 5))


def test_book_23_a_load_that_is_out_on_the_first_day_stays_in_the_count_of_stock(yard, settings):
    """12 stand in the godown and 8 are out, so 20 are owned. Counted as 12, Mark Out would take the
    8 off a second time. The runbook tells it to the person who counts."""
    dish = yard.item(12 + 8)
    booking = yard.trip({dish: 8}, at(12, 11), at(13, 11))

    def in_godown():
        look = look_at_count(*yard.place, dish, pieces=0, taking=False, now=NOW)
        return look.standing.in_godown

    yard.leaves(booking)
    assert in_godown() == 12

    yard.counted(booking)
    assert in_godown() == 20
    runbook = (settings.BASE_DIR / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    assert "a load that is still out counts too" in runbook


def test_avail_13_an_event_that_is_over_is_typed_in_on_the_next_free_day(yard, dish):
    """After a day the system was down (docs/RUNBOOK.md): yesterday's event needs a booking for its
    bill, and its pieces are promised again today."""
    today = yard.trip({dish: 20}, at(12, 14), at(13, 11))
    with pytest.raises(PiecesShort):
        yard.trip({dish: 15}, at(12, 11), at(13, 11))

    over = yard.trip({dish: 15}, at(13, 14), at(14, 11))
    yard.leaves(over)
    yard.counted(over, {"Dish": (14, 0)})

    assert yard.saved(over).status == Status.BACK
    assert {hold.booking: hold.pieces for hold in held(yard, dish)} == {today.pk: 20, over.pk: 1}


# A second trip


def test_godown_11_pieces_added_to_a_load_that_is_out_are_a_second_trip(yard, dish, booking):
    cloth = yard.item(40, name="Cloth")
    yard.leaves(booking)

    yard.change(booking, pieces={dish.pk: Edit(8, 10), cloth.pk: Edit(0, 12)})

    load = yard.load(booking)
    assert (load.is_second, load.pieces) == (True, 14)
    assert {line.item.name: line.waiting for line in load.lines} == {"Cloth": 12, "Dish": 2}
    second, _now = yard.leaves(booking, {"Cloth": 10}, now=at(12, 16))
    assert yard.parts(booking) == {
        "Dish": (10, 10),
        "Tray": (30, 30),
        "Fountain": (3, 3),
        "Cloth": (10, 10),
    }
    assert sorted(booked_and_loaded(yard, second)) == [(2, 2), (12, 10)]
    # It was Out already, so only the first load moved it on.
    assert [status for status, _by, _at in statuses(yard, booking)] == [Status.OUT]
    yard.assert_everything_agrees()


def test_godown_11_what_waits_can_be_lowered_or_taken_off_but_not_what_left(yard, dish, booking):
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 12)})

    yard.change(booking, pieces={dish.pk: Edit(12, 9)})
    assert yard.load(booking).pieces == 1
    yard.change(booking, pieces={dish.pk: Edit(9, 8)})
    assert yard.load(booking).parts == []
    with pytest.raises(ValidationError) as refused:
        yard.change(booking, pieces={dish.pk: Edit(8, 7)})

    said = "Dish: 8 left the godown already, so it cannot be less."
    assert refused.value.messages == [said]
    yard.assert_everything_agrees()


def test_godown_11_a_second_trip_never_takes_pieces_that_are_promised(yard, dish):
    first = yard.trip({dish: 8}, at(12, 14), at(14, 11))
    yard.leaves(first)
    other = yard.trip({dish: 10}, at(13, 14), at(15, 11))

    with pytest.raises(PiecesShort) as refused:
        yard.change(first, pieces={dish.pk: Edit(8, 11)})

    assert [one.look.short for one in refused.value.short] == [1]
    assert yard.short(other) == {}
    assert yard.change(first, pieces={dish.pk: Edit(8, 10)})[1]


def test_godown_11_a_second_trip_is_looked_at_from_now_though_the_first_left_early(yard, dish):
    """It has no loading time of its own, so it can leave at any moment."""
    booking = yard.trip({dish: 8}, at(14, 14), at(16, 11))
    yard.leaves(booking)
    # Everything else is away until the evening before the loading time.
    yard.trip({dish: 12}, at(12, 14), at(13, 20))

    with pytest.raises(PiecesShort):
        yard.change(booking, pieces={dish.pk: Edit(8, 9)})


# Undo


def test_godown_9_undoing_the_first_makes_it_booked_again_with_its_earlier_pieces(yard, booking):
    out, _now = yard.leaves(booking, {"Dish": 6, "Fountain": 5})

    undone, done_now = yard.undo(booking, now=at(12, 11))

    assert done_now
    assert (undone.pk, undone.undone_by, undone.undone_at) == (out.pk, yard.person, at(12, 11))
    assert yard.saved(booking).status == Status.BOOKED
    assert yard.parts(booking) == {"Dish": (8, 0), "Tray": (30, 0), "Fountain": (3, 0)}
    # Both steps are kept.
    assert [(status, moment) for status, _by, moment in statuses(yard, booking)] == [
        (Status.OUT, NOW),
        (Status.BOOKED, at(12, 11)),
    ]
    assert changes(yard, booking) == [
        ("Dish", 8, 6, NOW),
        ("Fountain", 3, 5, NOW),
        ("Dish", 6, 8, at(12, 11)),
        ("Fountain", 5, 3, at(12, 11)),
    ]
    assert yard.last_out(booking) is None
    yard.assert_everything_agrees()


def test_godown_9_and_avail_5_undone_it_holds_from_its_loading_time_again(yard, dish, booking):
    yard.leaves(booking)
    yard.undo(booking)
    (hold,) = held(yard, dish)
    assert (hold.kind, hold.starts) == (HoldKind.BOOKED, at(12, 14))

    yard.leaves(booking, now=at(12, 13))

    assert held(yard, dish)[0].starts == at(12, 13)


def test_godown_9_undoing_a_second_trip_leaves_it_out_with_that_load_waiting(yard, dish, booking):
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 12)})
    yard.leaves(booking, {"Dish": 3}, now=at(12, 16))

    yard.undo(booking, now=at(12, 17))

    assert yard.saved(booking).status == Status.OUT
    assert yard.parts(booking)["Dish"] == (12, 8)
    assert yard.load(booking).pieces == 4
    yard.assert_everything_agrees()
    # Then the first one is the last that counts.
    yard.undo(booking, now=at(12, 18))
    assert yard.saved(booking).status == Status.BOOKED
    assert yard.parts(booking)["Dish"] == (12, 0)
    yard.assert_everything_agrees()


def test_godown_9_what_was_added_for_a_second_trip_stays_when_the_first_is_undone(
    yard, dish, booking
):
    yard.leaves(booking, {"Dish": 6})
    yard.change(booking, pieces={dish.pk: Edit(6, 7)})

    yard.undo(booking)

    assert yard.parts(booking)["Dish"] == (9, 0)


def test_godown_9_only_the_last_one_is_undone_and_only_once(yard, dish, booking):
    first, _now = yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})
    second, _now = yard.leaves(booking)

    with pytest.raises(ValidationError) as refused:
        yard.undo(booking, out=first)

    assert "Undo that one first" in refused.value.messages[0]
    assert yard.undo(booking, out=second)[1]
    assert not yard.undo(booking, out=second)[1]
    assert yard.parts(booking)["Dish"] == (9, 8)


def test_godown_9_it_is_undone_only_until_the_return_check(yard, booking):
    out, _now = yard.leaves(booking)
    move_to(yard.saved(booking), Status.BACK, NOW)

    with pytest.raises(ValidationError) as refused:
        yard.undo(booking, out=out)

    assert refused.value.messages == ["It is Back now, so this cannot be undone any more."]
    assert yard.last_out(booking) == out


def test_godown_9_and_avail_15_an_undo_that_leaves_it_short_is_never_refused(yard, dish):
    booking = yard.trip({dish: 15}, at(12, 14), at(14, 11))
    yard.leaves(booking, {"Dish": 5})
    # Free since only 5 left, and promised to somebody else.
    other = yard.trip({dish: 15}, at(12, 15), at(14, 11))

    assert yard.undo(booking)[1]

    assert yard.short(booking) == {"Dish": 10}
    found = left_short(*yard.place, booking, NOW, before={})
    assert [(one.booking, one.pieces) for one in found] == [(other, 10)]


# The rows


def test_godown_7_a_line_of_an_out_is_written_once(yard):
    line = OutLineFactory()

    line.loaded = 5
    with pytest.raises(TypeError, match="written once"):
        line.save()


@pytest.fixture
def given_back(yard, dish, tray):
    """Of 20 dishes and a tray only the tray loaded, so the booking keeps 0 dishes, and another one
    takes 16. Then the Mark Out turns out to be wrong. Gives both."""
    first = yard.trip({dish: 20, tray: 1}, at(12, 14), at(20, 11))
    yard.leaves(first, loaded={"Dish": 0})
    return first, yard.trip({dish: 16}, at(14, 14), at(16, 11))


def left_by_an_undo(yard, booking):
    """The bookings that the page names after the undo, with the pieces they miss."""
    before = short_beside(*yard.place, yard.saved(booking), NOW)
    yard.undo(booking)
    found = left_short(*yard.place, yard.saved(booking), NOW, before=before)
    return [(one.booking.number, one.pieces) for one in found]


def test_avail_15_an_undo_that_gives_a_line_its_pieces_back_names_who_it_leaves_short(
    yard, given_back
):
    first, second = given_back

    assert left_by_an_undo(yard, first) == [(second.number, 16)]


def test_avail_15_an_undo_never_names_one_that_was_just_as_short_before(yard, dish, given_back):
    first, second = given_back
    yard.lose(dish, 20)
    assert yard.short(second) == {"Dish": 16}

    assert left_by_an_undo(yard, first) == []
    assert yard.short(second) == {"Dish": 16}


def test_avail_15_a_later_time_back_is_never_refused_while_a_second_trip_waits(yard, dish, tray):
    """The pieces that wait are left short by it, and it is still a fact."""
    booking = yard.trip({dish: 2, tray: 10}, at(12, 14), at(14, 11))
    yard.leaves(booking, loaded={"Tray": 4})
    yard.change(booking, pieces={tray.pk: Edit(4, 10)})
    yard.trip({tray: 48}, at(14, 14), at(16, 11))

    assert yard.change(booking, changes={"back_at": at(15, 11)})[1]

    assert yard.saved(booking).back_at == at(15, 11)
    assert yard.short(booking) == {"Tray": 6}


def test_a_line_of_an_out_is_about_one_thing_and_an_undo_says_who_and_when(yard, booking):
    out, _now = yard.leaves(booking)
    line, borrowed = lines_of_out(*yard.place, out)[0], lines_of_out(*yard.place, out)[-1]
    place = {"business": yard.business, "branch": yard.branch, "booked": 1, "loaded": 1}
    other = OutFactory(branch=yard.branch)

    for wrong in ({}, {"line": line.line, "borrowed": borrowed.borrowed}):
        with pytest.raises(IntegrityError), transaction.atomic():
            OutLine(**place, out=other, **wrong).save()
    other.undone_at = NOW
    with pytest.raises(IntegrityError), transaction.atomic():
        other.save()


# All of it together


def test_any_mix_of_stories_leaves_the_lines_the_loads_and_the_holds_as_one_story(yard):
    """Books, changes, marks Out with other counts, adds second trips and undoes, by chance, and
    looks after every step."""
    pick = random.Random(12)  # noqa: S311
    items = [yard.item(1000, name=f"Item {n}") for n in range(3)]
    bookings = [
        yard.trip(
            {item: pick.randint(1, 9) for item in items},
            at(12, 14),
            at(14, 11),
            borrowed={uuid.uuid7(): FOUNTAIN},
        )
        for _ in range(3)
    ]
    undone = 0
    for _ in range(60):
        booking = yard.saved(pick.choice(bookings))
        waits = {name: pick.randint(0, 9) for name in ("Item 0", "Item 1")}
        move = pick.choice(["leave", "leave", "undo", "add"])
        if move == "leave" and (parts := yard.load(booking).parts):
            names = {getattr(part, "item", part).name for part in parts}
            loaded = {name: pieces for name, pieces in waits.items() if name in names}
            if len(names) > len(loaded) or any(loaded.values()):
                yard.leaves(booking, loaded)
        elif move == "undo" and yard.last_out(booking):
            yard.undo(booking)
            undone += 1
        elif move == "add":
            item = pick.choice(items)
            now_there = yard.parts(booking)[item.name][0]
            yard.change(booking, pieces={item.pk: Edit(now_there, now_there + pick.randint(1, 5))})
        yard.assert_everything_agrees()

    assert undone > 5
