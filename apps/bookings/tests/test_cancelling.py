"""Cancelling an estimate or a booking, and making a copy of one (docs/rules/bookings.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.http import Http404

from apps.bookings.models import Booking, Status, StatusChange, WhyCancelled
from apps.bookings.selectors import lines_of, to_copy
from apps.bookings.services import keep_sent_day
from apps.bookings.tests.conftest import Office, at, on
from apps.bookings.tests.factories import move_to
from apps.stock.services import edit_item

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("booked", [False, True])
def test_book_20_an_estimate_or_a_booking_is_cancelled_with_a_reason_and_kept(office, booked):
    booking = office.make({office.item(): 4}, booked=booked)

    cancelled, cancelled_now = office.cancel(
        booking, why=WhyCancelled.CHOSE_ANOTHER, note=" They  told us today ", now=at(13, 9)
    )

    assert cancelled_now
    assert office.saved(cancelled).status == Status.CANCELLED
    changes = StatusChange.objects.for_business(office.business).for_branch(office.branch)
    last = changes.filter(booking=booking).latest("made_at")
    assert (last.status, last.why, last.note) == (
        Status.CANCELLED,
        WhyCancelled.CHOSE_ANOTHER,
        "They told us today",
    )
    assert (last.made_by, last.made_at) == (office.person, at(13, 9))


def test_book_20_its_pieces_are_free_at_once(office):
    dish = office.item(10)
    booking = office.booked({dish: 10})

    office.cancel(booking)

    assert office.booked({dish: 10}).status == Status.BOOKED


@pytest.mark.parametrize("why", ["", "no reason of ours"])
def test_book_20_a_cancel_always_has_a_reason_from_the_list(office, why):
    booking = office.booked({office.item(): 4})

    with pytest.raises(ValidationError) as refused:
        office.cancel(booking, why=why)

    assert list(refused.value.message_dict) == ["why"]
    assert office.saved(booking).status == Status.BOOKED


@pytest.mark.parametrize("status", [Status.OUT, Status.BACK, Status.BILLED])
def test_book_20_one_that_has_gone_out_is_not_cancelled(office, status):
    booking = move_to(office.booked({office.item(): 4}), status, at(19, 14))

    with pytest.raises(ValidationError):
        office.cancel(booking)

    assert office.saved(booking).status == status


def test_book_20_a_second_tap_changes_nothing(office):
    booking = office.booked({office.item(): 4})
    office.cancel(booking, why=WhyCancelled.PRICE)

    again, cancelled_now = office.cancel(booking, why=WhyCancelled.MISTAKE)

    assert (again, cancelled_now) == (booking, False)
    changes = StatusChange.objects.for_business(office.business).for_branch(office.branch)
    assert [change.why for change in changes.filter(status=Status.CANCELLED)] == ["price"]


# A copy


def test_book_10_a_copy_opens_with_the_customer_and_the_items(office):
    dish, tray = office.item(rent=Decimal("180.00")), office.item()
    fountain = {
        "name": "Fountain",
        "lender": "Another group",
        "pieces": 1,
        "rent": Decimal("900.00"),
        "cost": None,
    }
    earlier = office.make(
        {dish: 4, tray: 2}, borrowed={uuid.uuid7(): fountain}, note="Only for that day"
    )

    copied = to_copy(*office.place, earlier.pk)

    assert copied == {
        "customer": office.customer,
        "pieces": {dish.pk: 4, tray.pk: 2},
        "borrowed": [fountain],
    }


def test_book_10_and_22_a_copy_of_a_cancelled_one_is_a_new_record_at_todays_rents(office):
    dish = office.item(rent=Decimal("180.00"))
    earlier = office.booked({dish: 4})
    office.cancel(earlier)
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("250.00")})

    copied = to_copy(*office.place, earlier.pk)
    copy = office.make({dish: copied["pieces"][dish.pk]}, day=26, customer=copied["customer"])

    (line,) = lines_of(*office.place, [copy])
    assert (line.pieces, line.rent) == (4, Decimal("250.00"))
    assert (copy.number, copy.status) == (earlier.number + 1, Status.ESTIMATE)
    assert office.saved(earlier).status == Status.CANCELLED


def test_book_10_a_booking_of_another_branch_is_never_copied(office):
    with pytest.raises(Http404):
        to_copy(*office.place, Office().make({}, borrowed=a_borrowed_one()).pk)


def a_borrowed_one():
    return {uuid.uuid7(): {"name": "Arch", "lender": "Us", "pieces": 1, "rent": Decimal("1")}}


# Sent to the customer


def test_book_11_the_day_of_the_first_tap_is_kept_as_the_day_it_was_sent(office):
    booking = office.make({office.item(): 1})
    assert booking.sent_on is None

    keep_sent_day(*office.place, booking.pk, now=at(12, 23, 59))
    keep_sent_day(*office.place, booking.pk, now=at(14, 9))

    bookings = Booking.objects.for_business(office.business).for_branch(office.branch)
    assert bookings.get().sent_on == on(12)
