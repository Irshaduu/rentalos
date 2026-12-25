"""Venues (docs/rules/bookings.md, Venues)."""

import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bookings.models import Venue
from apps.bookings.selectors import venues_for
from apps.bookings.services import VenueTaken, add_venue
from apps.bookings.tests.factories import VenueFactory
from apps.businesses.tests.factories import BusinessFactory
from apps.core.tests.at_once import at_once
from apps.customers.tests.factories import CustomerFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def business(db):
    return BusinessFactory()


def add(business, key=None, **typed):
    boxes = {"name": "Grand Hall", "town": "Sample Town"} | typed
    return add_venue(business, key or uuid.uuid7(), **boxes)


def venues_of(business):
    return Venue.objects.for_business(business)


def test_venue_1_a_venue_is_saved_once_with_its_name_and_town(business):
    key = uuid.uuid7()

    venue, saved_now = add(business, key, name=" Grand  Hall ")
    again, saved_again = add(business, key)

    assert (saved_now, saved_again, again) == (True, False, venue)
    assert str(venues_of(business).get()) == "Grand Hall, Sample Town"


@pytest.mark.parametrize("missing", ["name", "town"])
def test_venue_1_a_venue_needs_both(business, missing):
    with pytest.raises(ValidationError) as refused:
        add(business, **{missing: " "})

    assert missing in refused.value.message_dict


def test_venue_1_the_same_name_in_the_same_town_is_the_same_venue(business):
    hall, _saved_now = add(business)

    with pytest.raises(VenueTaken) as refused:
        add(business, name="grand  HALL", town="sample town ")

    assert refused.value.venue == hall
    assert refused.value.message_dict == {
        "name": ["Grand Hall, Sample Town is saved already. Pick it from the list."]
    }
    # In another town, or of another business, it is another hall.
    assert add(business, town="Other Town")[1]
    assert add(BusinessFactory())[1]


@pytest.mark.django_db(transaction=True)
def test_venue_1_two_people_who_add_one_venue_at_the_same_moment():
    business = BusinessFactory()
    customer = CustomerFactory(business=business)

    # Which one comes first is left to chance, so a few pairs run, of halls and of homes.
    for number in range(3):
        for whose in [None, customer]:
            answers = at_once(
                *[
                    lambda name=name, whose=whose: add(business, name=name, customer=whose)
                    for name in [f"Hall {number}", f"HALL {number}"]
                ]
            )

            [refused] = [answer for answer in answers if isinstance(answer, Exception)]
            [(saved, _saved_now)] = [answer for answer in answers if isinstance(answer, tuple)]
            assert isinstance(refused, VenueTaken)
            assert refused.venue == saved


def test_venue_2_a_home_is_offered_on_its_own_customers_bookings_only(business):
    ours, theirs = (CustomerFactory(business=business) for _ in range(2))
    hall, _saved_now = add(business)
    home, _saved_now = add(business, name="Home", customer=ours)
    # The same name in the same town: each customer has a home of their own.
    their_home, _saved_now = add(business, name="Home", customer=theirs)
    VenueFactory()

    assert list(venues_for(business, ours)) == [hall, home]
    assert list(venues_for(business, theirs)) == [hall, their_home]
    assert list(venues_for(business)) == [hall]


def test_venue_2_one_customer_has_a_home_once(business):
    customer = CustomerFactory(business=business)
    home, _saved_now = add(business, name="Home", customer=customer)

    with pytest.raises(VenueTaken) as refused:
        add(business, name="HOME", customer=customer)

    assert refused.value.venue == home


def test_venue_2_a_form_sent_again_for_another_customer_never_gives_the_first_ones_home(business):
    ours, theirs = (CustomerFactory(business=business) for _ in range(2))
    key = uuid.uuid7()
    home, _saved_now = add(business, key, name="Home", customer=ours)

    # The customer on the form was changed after its home was saved.
    for customer in [theirs, None]:
        with pytest.raises(Http404):
            add(business, key, name="Home", customer=customer)

    assert add(business, key, name="Home", customer=ours) == (home, False)
    assert venues_of(business).get().customer == ours


def test_venue_2_a_home_never_belongs_to_another_businesss_customer(business):
    with pytest.raises(Http404):
        add(business, customer=CustomerFactory())
    with pytest.raises(ValidationError) as refused:
        VenueFactory.build(business=business, customer=CustomerFactory()).full_clean()

    assert list(refused.value.message_dict) == ["customer"]
    assert not venues_of(business).exists()


def test_cust_7_a_customer_with_a_home_cannot_be_deleted(business):
    customer = CustomerFactory(business=business)
    add(business, customer=customer)

    with pytest.raises(TypeError, match="never deleted"):
        customer.delete()


@pytest.mark.parametrize(
    "link",
    [
        "https://maps.app.goo.gl/AbCd123",
        "https://goo.gl/maps/AbCd123",
        "https://maps.google.com/?q=1.5,2.5",
        "https://maps.google.com/maps?q=Sample..Hall",
        "https://www.google.com/maps/place/Sample+Hall/@1.5,2.5,17z",
        "https://www.google.co.in/maps?q=1.5,2.5",
        "https://google.com/maps/@1.5,2.5,17z",
        "",
    ],
)
def test_venue_3_a_google_maps_link_is_taken(business, link):
    venue = VenueFactory(business=business)

    venue.map_link = link
    venue.full_clean()
    venue.save()

    assert venues_of(business).get().map_link == link


@pytest.mark.parametrize(
    "link",
    [
        "maps.app.goo.gl/AbCd123",
        "http://maps.app.goo.gl/AbCd123",
        "https://maps.app.goo.gl/",
        "https://example.com/maps/place",
        "https://maps.google.com.example.com/?q=1",
        "https://maps.google.com@example.com/",
        "https://www.google.com/mapsx/",
        "https://www.google.com/url?q=https://example.com",
        "https://maps.google.com/url?q=https://example.com",
        "https://www.google.com/maps/../url?q=https://example.com",
        "https://www.google.com/maps/%2E%2e/url?q=https://example.com",
        "https://www.google.com/maps/.%2e/url?q=https://example.com",
        "https://www.google.com/maps/x\\..\\..\\url?q=https://example.com",
        "https://goo.gl/maps/../AbCd123",
        "https://example.com/?https://maps.app.goo.gl/AbCd123",
        "https://maps.app.goo.gl/AbCd123 and more",
        "https://maps.app.goo.gl/AbCd123\n",
        "javascript:alert(1)",
        "Grand Hall",
    ],
)
def test_venue_3_any_other_link_is_refused_by_the_model_and_by_postgresql(business, link):
    venue = VenueFactory(business=business)
    venue.map_link = link

    with pytest.raises(ValidationError) as refused:
        venue.full_clean()
    with (
        pytest.raises(IntegrityError, match="bookings_venue_map_link_is_google_maps"),
        transaction.atomic(),
    ):
        venue.save()

    assert "Paste a Google Maps link" in refused.value.message_dict["map_link"][0]
