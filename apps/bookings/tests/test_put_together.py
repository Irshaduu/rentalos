"""The bookings and the homes of a customer that was typed twice (docs/rules/bookings.md, CUST-8).

The mark on the customer itself: apps/customers/tests/test_typed_twice.py.
"""

import uuid

import pytest
from django.http import Http404

from apps.bookings.models import Booking, Status, Venue, What
from apps.bookings.selectors import booking_changes, venues_for
from apps.bookings.services import add_venue, put_together
from apps.bookings.tests.conftest import at
from apps.bookings.tests.factories import BookingFactory, VenueFactory, move_to
from apps.businesses.tests.factories import BranchFactory
from apps.customers.services import add_customer, edit_customer
from apps.customers.tests.factories import CustomerFactory

pytestmark = pytest.mark.django_db

MAP = "https://maps.app.goo.gl/sample"
OTHER_MAP = "https://maps.app.goo.gl/other"


@pytest.fixture
def right(office):
    return CustomerFactory(business=office.business, name="Pearl Events", place="Sample Town")


@pytest.fixture
def wrong(office):
    return CustomerFactory(business=office.business, name="Perl Events", place="")


THAT_DAY = at(13, 9)


def join(office, wrong, right, now=THAT_DAY):
    return put_together(office.business, wrong.pk, right.pk, office.person, now=now)


def fresh(record):
    return type(record).objects.for_business(record.business).get(pk=record.pk)


def test_cust_8_every_booking_goes_to_the_right_one_whatever_its_status(office, right, wrong):
    dish = office.item(100)
    theirs = [office.make({dish: 1}, customer=wrong, booked=booked) for booked in (False, True)]
    theirs += [
        move_to(office.booked({dish: 1}, customer=wrong), status, at(12, 11))
        for status in (Status.OUT, Status.BACK, Status.BILLED)
    ]
    office.cancel(theirs[1])
    elsewhere = BookingFactory(branch=BranchFactory(business=office.business), customer=wrong)
    before = {booking.pk: office.saved(booking).status for booking in theirs}

    kept_one, done_now = join(office, wrong, right)

    assert (kept_one, done_now) == (right, True)
    bookings = Booking.objects.for_business(office.business)
    assert not bookings.filter(customer=wrong).exists()
    assert {booking.pk for booking in bookings.filter(customer=right)} == {
        *before,
        elsewhere.pk,
    }
    assert {booking.pk: office.saved(booking).status for booking in theirs} == before


def test_cust_8_it_is_kept_with_who_and_when(office, right, wrong):
    booking = office.make({office.item(): 1}, customer=wrong)

    join(office, wrong, right)

    (change,) = booking_changes(*office.place, booking, with_money=False)
    assert (change.what, change.was(), change.is_now()) == (
        What.CUSTOMER,
        "Perl Events",
        "Pearl Events, Sample Town",
    )
    assert (change.made_by, change.made_at) == (office.person, THAT_DAY)
    marked = fresh(wrong)
    assert (marked.right_one, marked.put_together_by) == (right, office.person)
    assert marked.put_together_at == THAT_DAY


def test_cust_8_the_wrong_one_takes_no_new_booking_and_no_new_home(office, right, wrong):
    join(office, wrong, right)

    for act in (
        lambda: office.make({office.item(): 1}, customer=wrong),
        lambda: office.change(office.make({office.item(): 1}), changes={"customer": wrong}),
        lambda: add_venue(
            office.business, uuid.uuid7(), name="Home", town="Sample Town", customer=wrong
        ),
    ):
        with pytest.raises(Http404):
            act()


def test_cust_8_its_number_can_be_typed_for_somebody_new_when_the_right_one_did_not_take_it(
    office, right, wrong
):
    number = wrong.phone
    join(office, wrong, right)

    added = add_customer(office.business, uuid.uuid7(), name="Lotus", kind="party", phone=number)

    assert added[1]


def test_cust_8_the_homes_go_to_the_right_one(office, right, wrong):
    home = VenueFactory(business=office.business, customer=wrong)
    booking = office.make({office.item(): 1}, customer=wrong, venue=home)

    join(office, wrong, right)

    assert home in venues_for(office.business, right)
    assert office.saved(booking).venue == home


@pytest.mark.parametrize(("theirs", "after"), [("", MAP), (OTHER_MAP, OTHER_MAP)])
def test_cust_8_of_two_homes_with_one_name_and_town_the_right_ones_is_kept(
    office, right, wrong, theirs, after
):
    place = {"business": office.business, "town": "Sample Town"}
    double = VenueFactory(**place, name="HOME", customer=wrong, map_link=MAP)
    home = VenueFactory(**place, name="Home", customer=right, map_link=theirs)
    hall = VenueFactory(business=office.business)
    at_home = office.make({office.item(): 1}, customer=wrong, venue=double)
    in_a_hall = office.make({office.item(): 1}, customer=wrong, venue=hall)

    join(office, wrong, right)

    assert (office.saved(at_home).venue, office.saved(in_a_hall).venue) == (home, hall)
    assert fresh(home).map_link == after
    assert [venue for venue in venues_for(office.business, right) if venue.customer] == [home]
    # Nothing is deleted.
    assert Venue.objects.for_business(office.business).filter(pk=double.pk).exists()


def test_cust_8_a_second_tap_changes_nothing(office, right, wrong):
    booking = office.make({office.item(): 1}, customer=wrong)
    join(office, wrong, right)

    assert join(office, wrong, right, now=at(14)) == (right, False)

    assert fresh(wrong).put_together_at == THAT_DAY
    assert len(booking_changes(*office.place, booking, with_money=False)) == 1


def test_cust_8_a_customer_put_together_is_still_named_on_an_old_change(office, right, wrong):
    """The words of a change stay as they were, whatever the customers are called later."""
    booking = office.make({office.item(): 1}, customer=wrong)
    join(office, wrong, right)

    edit_customer(office.business, right.pk, changes={"name": "Pearl and Sons"})

    (change,) = booking_changes(*office.place, booking, with_money=False)
    assert change.is_now() == "Pearl Events, Sample Town"
