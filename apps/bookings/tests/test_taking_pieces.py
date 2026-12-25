"""What a booking may take from the stock (docs/rules/availability.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError

from apps.bookings.models import Status
from apps.bookings.selectors import look_at_items
from apps.bookings.services import Edit, PiecesShort
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.bookings.tests.factories import move_to
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory
from apps.stock.models import Why
from apps.stock.services import change_count

pytestmark = pytest.mark.django_db


def refused_booking(office, booking, now=NOW):
    """The words that an estimate is refused with. It stays as it was."""
    with pytest.raises(PiecesShort) as refused:
        office.book(booking, now=now)
    saved = office.saved(booking)
    assert saved.status == Status.ESTIMATE
    return refused.value


def take_out(office, item, pieces):
    """Takes pieces out of the stock, though a booking needs them."""
    change_count(
        *office.place,
        uuid.uuid7(),
        office.person,
        item=item,
        pieces=pieces,
        why=Why.LOST,
        warned=True,
    )


# Making a booking


def test_book_12_an_estimate_becomes_a_booking_in_one_step(office):
    dish = office.item(10)
    estimate = office.make({dish: 8})

    booking, booked_now = office.book(estimate)
    again, booked_again = office.book(estimate)

    assert (booking.status, booked_now) == (Status.BOOKED, True)
    assert (again.status, booked_again) == (Status.BOOKED, False)


def test_book_12_it_needs_a_venue_and_a_date_that_has_not_passed(office):
    dish = office.item(10)
    with pytest.raises(ValidationError) as refused:
        office.book(office.make({dish: 1}, venue=None))
    assert refused.value.message_dict == {"venue": ["A booking needs its venue."]}

    estimate = office.make({dish: 1})
    with pytest.raises(ValidationError) as refused:
        office.book(estimate, now=at(21))
    assert set(refused.value.message_dict) == {"first_day"}
    # On the day itself it is not too late.
    assert office.book(estimate, now=at(20, 23, 59))[1]


def test_book_12_a_trip_that_is_over_is_never_booked(office):
    estimate = office.make(
        {office.item(): 1}, loading_at=at(20, 6), setup_at=at(20, 7), back_at=at(20, 12)
    )

    with pytest.raises(ValidationError) as refused:
        office.book(estimate, now=at(20, 12))

    assert set(refused.value.message_dict) == {"back_at"}


def test_avail_3_two_estimates_may_ask_for_the_same_pieces_and_one_is_booked(office):
    dish = office.item(10, name="Dish")
    first, second = office.make({dish: 8}), office.make({dish: 8})
    assert office.short(first) == office.short(second) == {}

    office.book(second)

    assert office.short(first) == {"Dish": 6}
    refused_booking(office, first)


def test_avail_13_a_refusal_names_each_item_how_many_are_short_and_who_holds_them(office):
    dish, tray, bowl = (office.item(10, name=name) for name in ("Dish", "Tray", "Bowl"))
    pearl, lotus = (
        CustomerFactory(business=office.business, name=name) for name in ("Pearl", "Lotus")
    )
    office.booked({dish: 6, tray: 9}, customer=pearl)
    office.booked({dish: 4}, customer=lotus)

    refused = refused_booking(office, office.make({dish: 5, tray: 5, bowl: 10}))

    assert refused.messages == [
        "Dish: 5 short. You own 10. Held by Pearl (booking 1001: 6 booked), "
        "Lotus (booking 1002: 4 booked).",
        "Tray: 4 short. You own 10. Held by Pearl (booking 1001: 9 booked).",
    ]
    assert [(one.line.item, one.look.short) for one in refused.short] == [(dish, 5), (tray, 4)]
    assert [hold.number for hold in refused.short[0].look.held_by] == [1001, 1002]


def test_avail_13_more_than_the_business_owns_is_refused_too(office):
    refused = refused_booking(office, office.make({office.item(10, name="Dish"): 12}))

    assert refused.messages == ["Dish: 2 short. You own 10."]


def test_avail_13_a_late_load_is_named_first(office):
    dish = office.item(10, name="Dish")
    office.booked({dish: 3})
    late = office.out({dish: 4}, at(8, 14), at(10, 11))

    refused = refused_booking(office, office.make({dish: 5}))

    (line,) = refused.short
    assert (line.look.short, line.look.held_by[0].number) == (2, late.number)
    assert [(load.hold.number, load.pieces) for load in line.look.late] == [(late.number, 2)]


def test_avail_13_a_booking_may_take_the_very_last_piece(office):
    dish = office.item(10)
    office.booked({dish: 6})

    office.booked({dish: 4})

    with pytest.raises(PiecesShort):
        office.booked({dish: 1})


def test_avail_13_pieces_held_only_in_the_middle_of_a_trip_are_seen(office):
    """Enough at the loading and at the end, and never enough in between."""
    dish = office.item(10)
    office.trip({dish: 6}, at(16, 9), at(17, 11))

    with pytest.raises(PiecesShort):
        office.trip({dish: 6}, at(14, 9), at(19, 11))


def test_bookings_of_another_branch_take_nothing_from_this_one(office):
    dish = office.item(10)
    elsewhere = Office(BranchFactory(business=office.business))

    office.booked({dish: 10})

    # The item is the same, and that branch has none of its pieces.
    assert elsewhere.short(elsewhere.make({dish: 1})) == {dish.name: 1}


# Its own trip


def test_avail_12_a_booking_never_competes_with_itself(office):
    dish = office.item(10)
    booking = office.booked({dish: 10})

    assert office.look(booking).short == []
    # It asks for more time, and all ten pieces are its own.
    office.change(booking, changes={"back_at": at(21, 18)})


def test_avail_12_a_trip_whose_loading_has_passed_looks_at_what_is_held_now(office):
    dish = office.item(10)
    other = office.trip({dish: 8}, at(12, 11), at(12, 15))
    estimate = office.trip({dish: 8}, at(12, 12), at(14, 11), booked=False)
    assert office.short(estimate) == {dish.name: 6}

    # At 3 the other load is counted. That this trip should have left at 12 changes nothing now.
    now = at(12, 15)
    move_to(other, Status.BACK, now)

    assert office.short(estimate, now) == {}
    assert office.book(estimate, now=now)[1]


# A saved one that asks for more


@pytest.fixture
def short_booking(office):
    """A booking of 8 dishes and 2 trays, 3 dishes short because pieces were lost since."""
    dish, tray = office.item(10, name="Dish"), office.item(10, name="Tray")
    booking = office.booked({dish: 8, tray: 2})
    take_out(office, dish, 5)
    assert office.short(booking) == {"Dish": 3}
    return booking, dish, tray


def test_avail_14_a_short_booking_can_still_be_changed_when_it_asks_for_no_more(
    office, short_booking
):
    booking, dish, _tray = short_booking

    office.change(booking, changes={"site_manager": "Sample Manager"})
    office.change(booking, pieces={dish.pk: Edit(8, 6)})
    # A shorter trip asks for less, and so does the same trip once more.
    office.change(booking, changes={"loading_at": at(19, 15), "back_at": at(21, 10)})
    office.change(booking, changes={"loading_at": at(19, 15), "back_at": at(21, 10)})

    assert office.short(booking) == {"Dish": 1}


def test_avail_14_more_of_an_item_that_is_free_is_no_matter_of_the_short_one(office, short_booking):
    booking, dish, tray = short_booking

    office.change(booking, pieces={tray.pk: Edit(2, 10)})

    with pytest.raises(PiecesShort) as refused:
        office.change(booking, pieces={tray.pk: Edit(10, 11)})
    assert refused.value.messages == ["Tray: 1 short. You own 10."]
    assert office.lines(booking) == {"Dish": 8, "Tray": 10}
    assert dish.pk not in {one.line.item_id for one in refused.value.short}


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"loading_at": at(19, 13)}, id="an earlier loading"),
        pytest.param({"back_at": at(21, 12)}, id="a later time back"),
        pytest.param({"first_day": on(21)}, id="another day"),
        pytest.param({"first_day": on(18)}, id="an earlier day"),
        pytest.param({"last_day": on(21)}, id="one day longer"),
    ],
)
def test_avail_14_a_booking_that_asks_for_more_time_is_checked_again(
    office, short_booking, changes
):
    booking, _dish, _tray = short_booking

    with pytest.raises(PiecesShort):
        office.change(booking, changes=changes)

    saved = office.saved(booking)
    assert (saved.first_day, saved.loading_at, saved.back_at) == (on(20), at(19, 14), at(21, 11))


def test_avail_14_more_pieces_of_a_short_item_are_refused(office, short_booking):
    booking, dish, _tray = short_booking

    with pytest.raises(PiecesShort) as refused:
        office.change(booking, pieces={dish.pk: Edit(8, 9)})

    assert refused.value.messages == ["Dish: 4 short. You own 5."]


def test_avail_14_a_longer_trip_that_meets_another_booking_is_refused(office):
    dish = office.item(10)
    booking = office.trip({dish: 8}, at(14, 9), at(15, 11))
    office.trip({dish: 8}, at(15, 14), at(17, 11))

    office.change(booking, changes={"back_at": at(15, 14)})
    with pytest.raises(PiecesShort):
        office.change(booking, changes={"back_at": at(15, 14, 1)})

    assert office.saved(booking).back_at == at(15, 14)


def test_avail_14_moving_a_loading_time_that_has_passed_asks_for_nothing_new(office, short_booking):
    booking, _dish, _tray = short_booking
    now = at(19, 18)

    # Nobody marked it Out. Both times are over, so the trip from now on is the same.
    office.change(booking, now=now, changes={"loading_at": at(19, 12)})
    with pytest.raises(PiecesShort):
        office.change(booking, now=now, changes={"back_at": at(21, 12)})


def test_avail_14_a_booking_whose_time_back_has_passed_needs_a_new_one_for_more_pieces(office):
    dish = office.item(10)
    booking = office.booked({dish: 2})
    now = at(21, 12)

    with pytest.raises(ValidationError) as refused:
        office.change(booking, now=now, pieces={dish.pk: Edit(2, 3)})
    assert set(refused.value.message_dict) == {"back_at"}

    changes = {"back_at": at(22, 11)}
    office.change(booking, now=now, changes=changes, pieces={dish.pk: Edit(2, 3)})
    assert office.lines(booking) == {dish.name: 3}


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"last_day": on(11), "back_at": at(11, 23)}, id="on an earlier day"),
        pytest.param({"back_at": at(12, 9)}, id="earlier today"),
        pytest.param({"back_at": NOW}, id="this very minute"),
        pytest.param({"last_day": on(11)}, id="moved back with the last day"),
    ],
)
def test_avail_14_a_new_time_back_that_has_passed_is_refused(office, changes):
    """It would hold the pieces until midnight, or with no end (AVAIL-4), and leave the next
    booking short without a word."""
    dish = office.item(10)
    days = {"first_day": on(10), "last_day": on(12), "now": at(9, 9)}
    booking = office.booked({dish: 8}, back_at=at(12, 14), **days)
    today = office.trip({dish: 8}, at(12, 16), at(13, 11), now=at(9, 9))
    later = office.booked({dish: 8})

    with pytest.raises(ValidationError) as refused:
        office.change(booking, changes=changes)

    assert set(refused.value.message_dict) == {"back_at"}
    assert office.saved(booking).back_at == at(12, 14)
    assert office.short(today) == office.short(later) == {}


def test_avail_14_a_time_back_that_passed_stops_no_other_change(office):
    booking = office.booked({office.item(): 2})

    # Nobody marked it Out. The site manager is no matter of its time back.
    office.change(booking, now=at(22), changes={"site_manager": "Sample Manager"})

    assert office.saved(booking).site_manager == "Sample Manager"


def test_an_estimate_may_ask_for_anything(office):
    dish = office.item(10, name="Dish")
    office.booked({dish: 8})
    estimate = office.make({dish: 1})

    office.change(
        estimate, pieces={dish.pk: Edit(1, 20)}, changes={"last_day": on(25), "back_at": at(26)}
    )

    assert office.short(estimate) == {"Dish": 18}


# A shortage that comes later


def test_avail_17_a_count_taken_out_shows_on_the_booking_and_changes_nothing_of_it(office):
    dish = office.item(10, name="Dish")
    booking = office.booked({dish: 8})

    take_out(office, dish, 5)

    assert office.short(booking) == {"Dish": 3}
    saved = office.saved(booking)
    assert (saved.status, office.lines(booking)) == (Status.BOOKED, {"Dish": 8})


def test_avail_17_a_load_that_gets_late_leaves_the_next_booking_short(office):
    dish = office.item(10, name="Dish")
    first = office.out({dish: 8}, at(11, 14), at(13, 11), now=at(11, 9))
    second = office.trip({dish: 8}, at(14, 14), at(16, 11))
    assert office.short(second) == {}

    # Due back at 11 and not counted: until midnight nothing of tomorrow changes.
    assert office.short(second, now=at(13, 23, 59)) == {}
    assert office.short(second, now=at(14)) == {"Dish": 6}

    move_to(first, Status.BACK, at(14, 9))
    assert office.short(second, now=at(14, 9)) == {}


def test_avail_17_the_form_and_the_save_count_in_the_same_way(office):
    dish, tray = office.item(10), office.item(10)
    office.out({dish: 4}, at(8, 14), at(10, 11))
    office.booked({dish: 3, tray: 9})
    estimate = office.make({dish: 6, tray: 6})

    typed = look_at_items(
        *office.place,
        {dish: 6, tray: 6},
        loading_at=estimate.loading_at,
        back_at=estimate.back_at,
        now=NOW,
        booking=estimate,
    )

    saved = {one.line.item_id: one.look for one in office.look(estimate).lines}
    assert typed == saved
    assert [typed[item.pk].short for item in (dish, tray)] == [3, 5]


def test_book_8_the_form_shows_what_is_free_over_its_own_trip(office):
    dish = office.item(10)
    booking = office.booked({dish: 4})
    office.trip({dish: 3}, at(20, 9), at(20, 12))
    trip = {"loading_at": at(19, 14), "back_at": at(21, 11), "now": NOW}

    def free(**more):
        looks = look_at_items(*office.place, {dish: 0}, **trip | more)
        return looks[dish.pk].standing.available

    assert free() == 3
    # A booking that is being changed has its own pieces free (AVAIL-12).
    assert free(booking=booking) == 7
    assert free(back_at=at(20, 9)) == 6
    assert free(loading_at=at(21, 11), back_at=at(22)) == 10


def test_avail_17_a_load_that_left_is_never_short_of_the_pieces_it_has(office):
    dish = office.item(10, name="Dish")
    out = office.out({dish: 8}, at(12, 9), at(14, 11))
    waits = office.trip({dish: 2}, at(12, 14), at(14, 11))

    take_out(office, dish, 2)

    # All 8 are with the first one, so the lost pieces are missed by the other.
    assert (office.short(out), office.short(waits)) == ({}, {"Dish": 2})


@pytest.mark.parametrize("ending", [Status.BACK, Status.BILLED])
def test_avail_17_a_load_counted_before_its_time_is_not_short(office, ending):
    booking = office.out({office.item(10): 8}, at(11, 14), at(13, 11))
    move_to(booking, ending, NOW)

    (line,) = office.look(booking).lines

    assert (line.look.needed, line.look.short, line.look.short_anyway) == (0, 0, 0)
    assert office.look(booking).short == []


@pytest.mark.parametrize("ending", [Status.BACK, Status.BILLED, Status.CANCELLED])
def test_avail_17_a_booking_that_is_over_is_never_short(office, short_booking, ending):
    booking, _dish, _tray = short_booking

    if ending == Status.CANCELLED:
        office.cancel(booking)
    else:
        move_to(booking, ending, NOW)

    assert office.look(booking).short == []
    assert [one.look.needed for one in office.look(booking).lines] == [0, 0]


def test_the_way_out_of_a_shortage_is_fewer_pieces_or_other_times(office):
    """BOOK-9, with borrowed pieces in test_borrowed.py."""
    dish = office.item(10)
    office.booked({dish: 8})
    estimate = office.make({dish: 5})

    office.change(estimate, pieces={dish.pk: Edit(5, 2)})
    assert office.book(estimate)[1]

    other = office.make({dish: 5})
    office.change(other, changes={"first_day": on(20) + timedelta(days=5)})
    assert office.book(other)[1]
