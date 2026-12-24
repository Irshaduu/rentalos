"""A customer that was typed twice, and the lock on a customer (docs/rules/bookings.md, CUST-8).

What happens to the bookings and the homes: apps/bookings/tests/test_put_together.py.
"""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.businesses.tests.factories import BusinessFactory
from apps.customers.models import Customer
from apps.customers.selectors import customer_list, find_customer, who_has_the_phone
from apps.customers.services import edit_customer, lock_customers, mark_typed_twice
from apps.customers.tests.factories import CustomerFactory
from apps.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def business():
    return BusinessFactory()


@pytest.fixture
def right(business):
    return CustomerFactory(business=business, name="Pearl Events")


@pytest.fixture
def wrong(business):
    return CustomerFactory(business=business, name="Perl Events", place="")


@pytest.fixture
def person():
    return UserFactory()


def fresh(customer):
    return Customer.objects.for_business(customer.business).get(pk=customer.pk)


def test_cust_8_the_wrong_one_is_marked_with_the_right_one_who_and_when(right, wrong, person):
    before = timezone.now()

    marked, kept, done_now = mark_typed_twice(wrong.business, wrong.pk, right.pk, person)

    assert (marked, kept, done_now) == (wrong, right, True)
    saved = fresh(wrong)
    assert (saved.right_one, saved.put_together_by) == (right, person)
    assert before <= saved.put_together_at <= timezone.now()
    assert fresh(right).right_one is None


@pytest.mark.parametrize("right_has_one", [False, True])
def test_cust_8_the_right_one_takes_the_phone_number_when_it_has_none(
    business, person, right_has_one
):
    right = CustomerFactory(business=business, phone="+919000000001" if right_has_one else "")
    wrong = CustomerFactory(business=business, phone="+919000000002")

    mark_typed_twice(business, wrong.pk, right.pk, person)

    assert fresh(right).phone == ("+919000000001" if right_has_one else "+919000000002")
    # The wrong one holds no number, so nobody is told that it has one.
    assert fresh(wrong).phone == ""
    looking = CustomerFactory.build(business=business, phone="+919000000002")
    assert who_has_the_phone(looking) == (None if right_has_one else right)


def test_cust_8_the_wrong_one_is_on_no_list_and_is_changed_no_more(right, wrong, person):
    business = wrong.business
    mark_typed_twice(business, wrong.pk, right.pk, person)

    assert customer_list(business).customers == [right]
    for act in (
        lambda: find_customer(business, wrong.pk),
        lambda: lock_customers(business, [right.pk, wrong.pk]),
        lambda: edit_customer(business, wrong.pk, changes={"name": "Perl"}),
    ):
        with pytest.raises(Http404):
            act()


def test_cust_8_a_second_tap_changes_nothing(right, wrong, person):
    mark_typed_twice(wrong.business, wrong.pk, right.pk, person)
    when = fresh(wrong).put_together_at

    later = when + timedelta(days=1)
    answer = mark_typed_twice(wrong.business, wrong.pk, right.pk, person, now=later)

    assert answer == (wrong, right, False)
    assert fresh(wrong).put_together_at == when


def test_cust_8_never_with_itself_nor_a_second_time(right, wrong, person):
    business = wrong.business
    third = CustomerFactory(business=business)

    def mark(one, other):
        return mark_typed_twice(business, one.pk, other.pk, person)

    with pytest.raises(ValidationError):
        mark(right, right)
    mark(wrong, right)

    # Both ways round, and the way back.
    for one, other in ((wrong, third), (third, wrong), (right, wrong)):
        with pytest.raises(ValidationError) as refused:
            mark(one, other)
        assert refused.value.messages == [
            "Perl Events was put together with another customer already."
        ]
    # The right one may still turn out to be typed twice itself.
    assert mark(right, third) == (right, third, True)


def test_cust_8_a_customer_of_another_business_is_not_found(right, person):
    theirs = CustomerFactory()

    for one, other in ((theirs, right), (right, theirs)):
        with pytest.raises(Http404):
            mark_typed_twice(right.business, one.pk, other.pk, person)
    assert fresh(right).right_one is None


def test_cust_8_postgresql_holds_a_mark_that_is_whole(right, wrong, person):
    marks = Customer.objects.for_business(wrong.business).filter(pk=wrong.pk)
    whole = {
        "right_one": right,
        "put_together_by": person,
        "put_together_at": timezone.now(),
        "phone": "",
    }
    broken = [
        {"right_one": wrong},
        {"right_one": None},
        {"put_together_by": None},
        {"put_together_at": None},
        {"phone": "+919000000001"},
    ]

    for part in broken:
        with pytest.raises(IntegrityError), transaction.atomic():
            marks.update(**whole | part)
    assert marks.update(**whole) == 1


def test_customers_are_locked_in_the_order_of_their_keys(business):
    keys = [CustomerFactory(business=business).pk for _ in range(3)]

    with CaptureQueriesContext(connection) as queries:
        locked = lock_customers(business, [keys[2], keys[0], keys[1], keys[0]])

    assert list(locked) == sorted(keys)
    (query,) = queries.captured_queries
    assert 'ORDER BY "customers_customer"."id" ASC FOR NO KEY UPDATE' in query["sql"]
