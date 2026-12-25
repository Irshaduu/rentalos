"""Making an estimate, or a booking at once (docs/rules/bookings.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bookings.models import Booking, BookingLine, Status, StatusChange
from apps.bookings.selectors import borrowed_of, find_booking, lines_of, rent_and_cost
from apps.bookings.services import PiecesShort, make_estimate
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.bookings.tests.factories import (
    BookingFactory,
    BookingLineFactory,
    BorrowedItemFactory,
    VenueFactory,
)
from apps.businesses.tests.factories import BranchFactory
from apps.customers.tests.factories import CustomerFactory
from apps.stock.services import edit_item

pytestmark = pytest.mark.django_db


def bookings_of(office):
    return Booking.objects.for_business(office.business).for_branch(office.branch)


def refused_boxes(office, pieces, **typed):
    """The boxes that a new estimate is refused for."""
    with pytest.raises(ValidationError) as refused:
        office.make(pieces, **typed)
    assert not bookings_of(office).exists()
    return set(refused.value.message_dict)


# One record, one number


def test_book_1_numbers_start_at_1001_in_each_branch_and_go_up_by_one(office):
    elsewhere = Office(BranchFactory(business=office.business))

    assert [office.make({office.item(): 1}).number for _ in range(3)] == [1001, 1002, 1003]
    assert elsewhere.make({elsewhere.item(): 1}).number == 1001


def test_book_1_a_save_that_fails_uses_no_number(office):
    dish = office.item(10)
    assert office.make({dish: 1}).number == 1001

    with pytest.raises(PiecesShort):
        office.booked({dish: 11})
    with pytest.raises(ValidationError):
        office.make({dish: 1}, event=" ")

    assert office.make({dish: 1}).number == 1002


def test_book_1_a_number_is_given_once_in_a_branch_by_postgresql(office):
    booking = office.make({office.item(): 1})

    with pytest.raises(IntegrityError), transaction.atomic():
        BookingFactory(branch=office.branch, number=booking.number)


def test_book_1_an_estimate_and_its_booking_are_one_record_with_one_number(office):
    estimate = office.make({office.item(): 1})

    booking, _booked_now = office.book(estimate)

    assert (booking.pk, booking.number, booking.status) == (estimate.pk, 1001, Status.BOOKED)
    assert bookings_of(office).get() == booking


def test_book_2_every_change_of_status_is_kept_with_who_and_when(office):
    estimate = office.make({office.item(): 1})
    office.book(estimate, now=at(12, 11))
    office.cancel(estimate, now=at(13, 9))
    at_once = office.booked({office.item(): 1})

    changes = StatusChange.objects.for_business(office.business).for_branch(office.branch)
    kept = changes.order_by("made_at").values_list("status", "made_at", "made_by")

    assert list(kept.filter(booking=estimate)) == [
        (Status.ESTIMATE, NOW, office.person.pk),
        (Status.BOOKED, at(12, 11), office.person.pk),
        (Status.CANCELLED, at(13, 9), office.person.pk),
    ]
    assert list(kept.filter(booking=at_once)) == [(Status.BOOKED, NOW, office.person.pk)]


# What it needs


def test_book_3_an_estimate_needs_the_events_name_and_at_least_one_item(office):
    dish = office.item()

    assert refused_boxes(office, {dish: 1}, event="  ") == {"event"}
    assert refused_boxes(office, {}) == {NON_FIELD_ERRORS}
    assert refused_boxes(office, {dish: 0}) == {NON_FIELD_ERRORS}
    # Every reason comes at once.
    assert refused_boxes(office, {}, event="") == {"event", NON_FIELD_ERRORS}


def test_book_3_a_borrowed_item_is_enough_when_it_has_pieces(office):
    fountain = {"name": "Fountain", "lender": "Another group", "pieces": 1, "rent": Decimal("900")}

    assert refused_boxes(office, {}, borrowed={uuid.uuid7(): fountain | {"pieces": 0}}) == {
        NON_FIELD_ERRORS
    }
    booking = office.make({}, borrowed={uuid.uuid7(): fountain})

    assert [one.name for one in borrowed_of(*office.place, booking)] == ["Fountain"]


def test_book_3_the_venue_can_wait_until_it_is_booked(office):
    assert office.make({office.item(): 1}, venue=None).venue is None


def test_book_3_the_date_of_a_new_one_is_never_in_the_past(office):
    dish = office.item()
    times = {"loading_at": at(12, 11), "setup_at": at(12, 12), "back_at": at(13, 11)}

    assert "first_day" in refused_boxes(office, {dish: 1}, day=11, last_day=on(12), **times)
    assert office.make({dish: 1}, day=12, **times).first_day == on(12)


def test_book_3_no_date_is_more_than_two_years_ahead(office):
    dish = office.item()
    last = 12 + 730

    assert refused_boxes(office, {dish: 1}, day=last + 1) == {"first_day"}
    assert refused_boxes(office, {dish: 1}, last_day=on(last + 1)) == {"last_day"}
    assert refused_boxes(office, {dish: 1}, back_at=at(last + 1, 11)) == {"back_at"}
    assert office.make({dish: 1}, day=last - 1).first_day == on(last - 1)


def test_book_24_a_new_one_is_never_saved_with_a_loading_time_in_the_past(office):
    dish = office.item()

    assert refused_boxes(office, {dish: 1}, day=12, loading_at=at(12, 9, 59)) == {"loading_at"}
    # The minute it is now is not past, however many seconds of it are over.
    now = NOW + timedelta(seconds=40)
    assert office.make({dish: 1}, day=12, loading_at=NOW, now=now).loading_at == NOW


OUT_OF_ORDER = [
    pytest.param({"setup_at": at(19, 14)}, "setup_at", id="the setup at the loading time"),
    pytest.param({"back_at": at(19, 15)}, "back_at", id="back before the setup"),
    pytest.param({"last_day": on(19)}, "last_day", id="the last day before the first"),
    pytest.param(
        {"loading_at": at(21), "setup_at": at(21, 1)},
        "loading_at",
        id="loading at midnight after the first day",
    ),
    pytest.param({"back_at": at(19, 23, 59)}, "back_at", id="back a minute before the last day"),
]


@pytest.mark.parametrize(("typed", "box"), OUT_OF_ORDER)
def test_book_5_the_times_are_in_order_with_the_events_days_between_them(office, typed, box):
    assert box in refused_boxes(office, {office.item(): 1}, **typed)


@pytest.mark.parametrize(("typed", "box"), OUT_OF_ORDER)
def test_book_5_postgresql_holds_the_order_too(office, typed, box):
    booking = office.make({office.item(): 1})

    with pytest.raises(IntegrityError) as refused, transaction.atomic():
        bookings_of(office).filter(pk=booking.pk).update(**typed)

    assert refused.value.__cause__.diag.constraint_name.startswith("bookings_booking_")


def test_book_5_a_whole_trip_on_the_events_day_is_fine(office):
    times = {"loading_at": at(20), "setup_at": at(20, 1), "back_at": at(20, 23, 59)}

    assert office.make({office.item(): 1}, **times).back_at == at(20, 23, 59)


def test_book_6_an_event_over_several_days_pays_its_rent_once(office):
    dish = office.item(rent=Decimal("180.00"))
    booking = office.make({dish: 10}, last_day=on(23))

    assert booking.back_at == at(24, 11)
    assert rent_and_cost(lines_of(*office.place, [booking]), []).rent == Decimal("1800.00")


# Its lines


def test_book_7_the_rent_is_copied_from_the_stock_when_the_item_is_added(office):
    dish = office.item(rent=Decimal("180.00"))
    booking = office.make({dish: 3})

    # STOCK-13: a later rent never changes a saved line.
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("250.00")})

    (line,) = lines_of(*office.place, [booking])
    assert (line.pieces, line.rent, line.amount) == (3, Decimal("180.00"), Decimal("540.00"))


def test_book_7_an_item_is_on_a_booking_once_by_postgresql(office):
    dish = office.item()
    booking = office.make({dish: 3})

    with pytest.raises(IntegrityError), transaction.atomic():
        BookingLineFactory(branch=office.branch, booking=booking, item=dish)


def test_book_7_an_item_of_another_business_is_not_found(office):
    with pytest.raises(Http404):
        office.make({Office().item(): 1})

    assert not bookings_of(office).exists()


def test_the_lines_stand_in_the_order_of_every_list(office):
    """The categories in their order, then the items by name (GODOWN-4)."""
    first, second = (office.item().category for _ in range(2))
    names = [("Vase", second), ("bowl", first), ("Tray", first), ("Arch", second)]
    booking = office.make({office.item(name=name, category=shelf): 1 for name, shelf in names})

    lines = lines_of(*office.place, [booking])

    assert [line.item.name for line in lines] == ["bowl", "Tray", "Arch", "Vase"]


def test_book_9_an_estimate_is_saved_while_an_item_is_short_and_says_so(office):
    dish, tray = office.item(10, name="Dish"), office.item(10, name="Tray")
    office.booked({dish: 8, tray: 2})

    estimate = office.make({dish: 5, tray: 5})

    assert estimate.status == Status.ESTIMATE
    assert office.short(estimate) == {"Dish": 3}
    with pytest.raises(PiecesShort):
        office.book(estimate)


# A booking at once, and the same form twice


def test_book_13_a_yes_on_the_first_call_is_saved_as_a_booking_at_once(office):
    dish = office.item(10)

    booking = office.booked({dish: 8})

    assert booking.status == Status.BOOKED
    with pytest.raises(PiecesShort):
        office.booked({dish: 3})
    with pytest.raises(ValidationError) as refused:
        office.booked({dish: 1}, venue=None)
    assert set(refused.value.message_dict) == {"venue"}
    assert bookings_of(office).get() == booking


def test_book_23_a_load_that_is_out_for_tomorrow_keeps_the_real_day_of_its_event(office):
    """It left the day before, as most do (BOOK-4), so its pieces are back a day after the event."""
    dish = office.item(10)

    booking = office.booked({dish: 8}, day=13, now=at(12, 15))

    assert (booking.first_day, booking.last_day) == (on(13), on(13))
    assert (booking.loading_at, booking.back_at) == (at(12, 16), at(14, 11))


def test_book_23_a_load_that_is_out_on_the_first_day_can_be_typed_in(office):
    """With today as its day, and the times that the form fills in (BOOK-24)."""
    dish = office.item(10)

    booking = office.booked({dish: 8}, day=12)

    assert (booking.loading_at, booking.back_at) == (at(12, 11), at(13, 11))
    with pytest.raises(PiecesShort):
        office.booked({dish: 3}, day=13, loading_at=at(12, 12), setup_at=at(12, 14))


@pytest.mark.parametrize("booked", [False, True])
def test_book_14_the_same_form_sent_twice_makes_one_record_and_uses_one_number(office, booked):
    dish, key = office.item(10), uuid.uuid7()

    first = office.make({dish: 8}, key=key, booked=booked)
    second = office.make({dish: 8}, key=key, booked=booked)

    assert (second, second.number) == (first, 1001)
    assert office.lines(first) == {dish.name: 8}
    assert StatusChange.objects.for_business(office.business).count() == 1
    assert office.make({dish: 1}).number == 1002


def test_book_14_a_key_used_in_another_branch_is_not_found(office):
    elsewhere = Office(BranchFactory(business=office.business))
    key = uuid.uuid7()
    elsewhere.make({elsewhere.item(): 1}, key=key)

    with pytest.raises(Http404):
        office.make({office.item(): 1}, key=key)
    with pytest.raises(Http404):
        find_booking(*office.place, key)


# The event's details, the customer and the venue


def test_book_19_the_details_are_kept_and_none_is_needed(office):
    dish = office.item()
    plain = office.make({dish: 1})
    assert (plain.site_manager, plain.service_staff) == ("", 0)
    assert (plain.note, plain.for_godown) == ("", "")
    assert (plain.contact_name, plain.contact_phone) == ("", "")

    full = office.make(
        {dish: 1},
        site_manager=" Sample  Manager ",
        service_staff=12,
        contact_name="Sample Uncle",
        contact_phone="90000 00001",
        note="The gate is at the back",
        for_godown=" Bring  the long table ",
    )

    full.refresh_from_db()
    assert (full.site_manager, full.service_staff) == ("Sample Manager", 12)
    assert (full.contact_name, full.contact_phone) == ("Sample Uncle", "+919000000001")
    assert (full.note, full.for_godown) == ("The gate is at the back", "Bring the long table")


def test_venue_2_a_booking_is_never_at_the_home_of_another_customer(office):
    dish = office.item()
    home = VenueFactory(business=office.business, customer=office.customer)
    neighbour = VenueFactory(
        business=office.business, customer=CustomerFactory(business=office.business)
    )

    assert office.make({dish: 1}, venue=home).venue == home
    with pytest.raises(ValidationError) as refused:
        office.make({dish: 1}, venue=neighbour)
    assert set(refused.value.message_dict) == {"venue"}


def test_a_customer_or_a_venue_of_another_business_is_refused(office):
    dish = office.item()
    with pytest.raises(Http404):
        office.make({dish: 1}, customer=CustomerFactory())
    with pytest.raises(ValidationError) as refused:
        office.make({dish: 1}, venue=VenueFactory())

    assert set(refused.value.message_dict) == {"venue"}
    assert not bookings_of(office).exists()


def test_only_what_a_person_types_goes_into_the_services(office):
    for box in ("status", "number", "sent_on"):
        with pytest.raises(ValueError, match=box):
            office.make({office.item(): 1}, **{box: 1})
    with pytest.raises(ValueError, match="booking"):
        office.make({}, borrowed={uuid.uuid7(): {"pieces": 1, "booking": 1}})


def test_with_no_moment_given_a_save_reads_the_clock(office):
    booking = BookingFactory.build(branch=office.branch)
    boxes = ("event", "first_day", "last_day", "loading_at", "setup_at", "back_at")

    saved, saved_now = make_estimate(
        *office.place,
        uuid.uuid7(),
        office.person,
        customer=office.customer,
        pieces={office.item().pk: 1},
        **{box: getattr(booking, box) for box in boxes},
    )

    assert saved_now
    assert find_booking(*office.place, saved.pk).loading_at == saved.loading_at


def test_a_line_taken_off_shows_on_no_list(office):
    booking = office.make({office.item(): 3})
    BookingLineFactory(branch=office.branch, booking=booking, pieces=0)
    BorrowedItemFactory(branch=office.branch, booking=booking, pieces=0)

    assert len(lines_of(*office.place, [booking])) == 1
    assert borrowed_of(*office.place, booking) == []
    assert BookingLine.objects.for_business(office.business).count() == 2
