"""Customers (docs/rules/bookings.md, Customers)."""

import uuid

import pytest
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.businesses.tests.factories import BusinessFactory
from apps.core.tests.at_once import at_once
from apps.core.tests.test_phones import SHAPES
from apps.customers.models import Customer, Kind
from apps.customers.selectors import customer_list
from apps.customers.services import PhoneTaken, add_customer, edit_customer
from apps.customers.tests.factories import CustomerFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def business(db):
    return BusinessFactory()


def customers_of(business):
    return Customer.objects.for_business(business)


def add(business, key=None, **typed):
    """Adds a customer as its form does, with any box changed by the test."""
    boxes = {"name": "Pearl Events", "kind": Kind.COMPANY} | typed
    return add_customer(business, key or uuid.uuid7(), **boxes)


def names(business, search):
    return [customer.name for customer in customer_list(business, search=search).customers]


# Adding


def test_cust_1_a_customer_needs_only_a_name(business):
    customer, saved_now = add(business, name="  Pearl   Events ")

    customer.refresh_from_db()
    assert saved_now
    assert (customer.name, customer.kind) == ("Pearl Events", Kind.COMPANY)
    assert (customer.phone, customer.place) == ("", "")


def test_cust_1_a_customer_keeps_its_kind_phone_and_place(business):
    customer, _saved_now = add(
        business, kind=Kind.PARTY, phone="90000 00001", place=" Sample  Town "
    )

    customer.refresh_from_db()
    assert (customer.kind, customer.phone) == (Kind.PARTY, "+919000000001")
    assert customer.name_and_place == "Pearl Events, Sample Town"


@pytest.mark.parametrize(
    ("wrong", "box"),
    [({"name": " "}, "name"), ({"name": "\u200d"}, "name"), ({"kind": "friend"}, "kind")],
)
def test_cust_1_a_customer_with_no_name_or_an_unknown_kind_is_refused(business, wrong, box):
    with pytest.raises(ValidationError) as refused:
        add(business, **wrong)

    assert box in refused.value.message_dict
    assert not customers_of(business).exists()


def test_cust_1_the_same_form_sent_twice_adds_one_customer(business):
    key = uuid.uuid7()

    first, saved_now = add(business, key, phone="90000 00001")
    second, saved_again = add(business, key, phone="90000 00001")

    assert (saved_now, saved_again, second) == (True, False, first)
    assert customers_of(business).count() == 1


def test_cust_7_nothing_in_the_code_deletes_a_customer():
    code = {
        path: path.read_text(encoding="utf-8")
        for app in ["customers", "bookings"]
        for path in (settings.BASE_DIR / "apps" / app).rglob("*.py")
        if "tests" not in path.parts
    }

    assert code
    assert [str(path) for path, text in code.items() if "delete(" in text] == []


# One phone number, one customer


@pytest.mark.parametrize("typed", ["9000000001", "+91 90000-00001", "090000 00001"])
def test_cust_2_a_taken_number_names_who_has_it_however_it_was_typed(business, typed):
    pearl, _saved_now = add(business, phone="90000 00001", place="Sample Town")

    with pytest.raises(PhoneTaken) as refused:
        add(business, name="Pearl", phone=typed)

    assert refused.value.customer == pearl
    assert refused.value.message_dict == {
        "phone": ["Pearl Events, Sample Town has this number already."]
    }
    assert customers_of(business).get() == pearl


def test_cust_2_many_customers_may_have_no_number(business):
    add(business)
    add(business)

    assert customers_of(business).count() == 2


def test_cust_2_another_business_may_have_the_same_customer(business):
    CustomerFactory(phone="+919000000001")

    _customer, saved_now = add(business, phone="90000 00001")

    assert saved_now


def test_cust_2_an_edit_cannot_take_the_number_of_another_customer(business):
    pearl, _saved_now = add(business, phone="90000 00001")
    other, _saved_now = add(business, name="Grand Events", phone="90000 00002")

    with pytest.raises(PhoneTaken) as refused:
        edit_customer(business, other.pk, changes={"name": "Grand", "phone": "9000000001"})

    assert refused.value.customer == pearl
    other.refresh_from_db()
    assert (other.name, other.phone) == ("Grand Events", "+919000000002")


@pytest.mark.django_db(transaction=True)
def test_cust_2_two_people_who_add_one_number_at_the_same_moment():
    business = BusinessFactory()

    # Which one comes first is left to chance, so a few pairs run.
    for number in range(9000000001, 9000000005):
        answers = at_once(
            *[
                lambda name=name, phone=str(number): add(business, name=name, phone=phone)
                for name in ["Pearl", "Grand"]
            ]
        )

        saved = customers_of(business).get(phone=f"+91{number}")
        [refused] = [answer for answer in answers if isinstance(answer, Exception)]
        assert isinstance(refused, PhoneTaken)
        assert refused.customer == saved


@pytest.mark.django_db(transaction=True)
def test_cust_2_two_people_who_give_one_number_to_two_customers_at_the_same_moment():
    business = BusinessFactory()

    for number in range(9000000001, 9000000005):
        pair = [CustomerFactory(business=business, phone="") for _ in range(2)]
        answers = at_once(
            *[
                lambda key=one.pk, phone=str(number): edit_customer(
                    business, key, changes={"phone": phone}
                )
                for one in pair
            ]
        )

        saved = customers_of(business).get(phone=f"+91{number}")
        [refused] = [answer for answer in answers if isinstance(answer, Exception)]
        assert isinstance(refused, PhoneTaken)
        assert refused.customer == saved


@pytest.mark.parametrize("phone", ["9000000001", "+91 90000 00001", "+91"])
def test_postgresql_keeps_a_number_only_in_its_one_form(business, phone):
    customer = CustomerFactory(business=business)

    # update() goes past every check of the model.
    with (
        pytest.raises(IntegrityError, match="customers_customer_phone_kept_form"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE customers_customer SET phone = %s WHERE id = %s", [phone, customer.pk]
        )


# Finding one


def test_cust_3_two_customers_may_have_one_name_and_stand_by_their_place(business):
    for place in ["Sample Town", "Other Town"]:
        add(business, place=place)

    listed = customer_list(business).customers

    assert [customer.name_and_place for customer in listed] == [
        "Pearl Events, Other Town",
        "Pearl Events, Sample Town",
    ]


@pytest.mark.parametrize(
    "search",
    [
        "pearl",
        "EVENTS  pearl,",
        "sample tow",
        "town pearl",
        "9000000001",
        "90000 00001",
        "+91 90000 00001",
        "0091 90000-00001",
        "090000 00001",
        "00001",
        "pearl 90000 00001",
        "",
    ],
)
def test_cust_4_a_customer_is_found_by_name_place_or_phone_however_it_was_typed(business, search):
    add(business, phone="90000 00001", place="Sample Town")

    assert names(business, search) == ["Pearl Events"]


@pytest.mark.parametrize("search", [*SHAPES, "pearl +91 (0) 90000 00001", "+91 (0) 90000 000"])
def test_cust_4_the_search_finds_a_number_in_every_shape_its_box_takes(business, search):
    add(business, phone="90000 00001")
    add(business, name="Grand Events", phone="90000 10000")

    assert names(business, search) == ["Pearl Events"]


@pytest.mark.parametrize(
    ("typed", "searches"),
    [
        ("0400 200 0001", ["+91 (0400) 2000001", "04002000001", "0400", "400 200"]),
        ("+44 20 0000 0001", ["+44 (0)20 0000 0001", "0044 (0) 20 0000", "44 20", "0000 0001"]),
    ],
)
def test_cust_4_a_landline_and_a_number_of_another_country_are_found_too(business, typed, searches):
    add(business, phone=typed)

    assert [names(business, search) for search in searches] == [["Pearl Events"]] * len(searches)


@pytest.mark.parametrize("search", ["pearls", "pearl grand", "90000 00002", "pearl 90000 00002"])
def test_cust_4_every_part_of_a_search_must_be_found(business, search):
    add(business, phone="90000 00001", place="Sample Town")

    assert names(business, search) == []


def test_cust_4_a_whole_number_finds_only_its_customer(business):
    add(business, phone="90000 00001")
    # Each half of the first number is a part of this one.
    add(business, name="Grand Events", phone="90000 10000")

    assert names(business, "90000 00001") == ["Pearl Events"]


def test_cust_4_a_number_in_a_name_is_found_too(business):
    add(business, name="Studio 24", place="Sample Town")
    add(business, phone="90000 00001")

    assert names(business, "studio 24") == ["Studio 24"]


def test_a_search_says_how_many_customers_there_are_in_all(business):
    add(business)
    add(business, name="Grand Events")
    CustomerFactory()

    listed = customer_list(business, search=" grand ")

    assert (listed.customer_count, listed.search) == (2, "grand")


# Editing


def test_an_edit_changes_only_the_boxes_it_was_given(business):
    customer, _saved_now = add(business, phone="90000 00001", place="Sample Town")

    edit_customer(business, customer.pk, changes={"name": " Pearl  Weddings "})

    customer.refresh_from_db()
    assert (customer.name, customer.phone) == ("Pearl Weddings", "+919000000001")


def test_a_number_can_be_taken_away_and_given_to_another(business):
    first, _saved_now = add(business, phone="90000 00001")
    second, _saved_now = add(business, name="Grand Events")

    edit_customer(business, first.pk, changes={"phone": ""})

    assert edit_customer(business, second.pk, changes={"phone": "90000 00001"}).phone


def test_an_edit_with_nothing_changed_is_fine(business):
    customer, _saved_now = add(business)

    assert edit_customer(business, customer.pk, changes={}) == customer


def test_an_edit_takes_only_what_an_edit_may_change(business):
    customer, _saved_now = add(business)

    with pytest.raises(ValueError, match="business"):
        edit_customer(business, customer.pk, changes={"business": BusinessFactory()})


def test_a_customer_of_another_business_is_not_found(business):
    with pytest.raises(Http404):
        edit_customer(business, CustomerFactory().pk, changes={"name": "Ours now"})
