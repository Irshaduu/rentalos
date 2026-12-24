"""The calls to make about an estimate (docs/rules/bookings.md, Follow-ups).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.bookings.models import FollowUp
from apps.bookings.selectors import calls_due
from apps.bookings.services import call_again
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.bookings.tests.factories import FollowUpFactory

pytestmark = pytest.mark.django_db


def follow_ups(office, booking):
    """Each follow-up of an estimate: (call on, what they said, done at)."""
    theirs = FollowUp.objects.for_business(office.business).for_branch(office.branch)
    return list(
        theirs.filter(booking=booking).order_by("pk").values_list("call_on", "said", "done_at")
    )


def call(office, booking, day, *, key=None, now=NOW, **more):
    return call_again(
        *office.place,
        booking.pk,
        key or uuid.uuid7(),
        office.person,
        call_on=on(day),
        now=now,
        **more,
    )


def due(office, now=NOW):
    return [follow_up.booking.number for follow_up in calls_due(*office.place, now)]


@pytest.mark.parametrize(
    ("event_day", "call_on"),
    [
        pytest.param(30, 14, id="in 2 days"),
        pytest.param(19, 14, id="exactly 7 days away"),
        pytest.param(18, 13, id="less than 7 days away: tomorrow"),
        pytest.param(13, 13, id="an event tomorrow"),
        # Tomorrow it is over, and nobody would see the call (FOLLOW-5).
        pytest.param(12, 12, id="an event tonight: today"),
    ],
)
def test_follow_1_a_new_estimate_gets_a_follow_up_by_itself(office, event_day, call_on):
    estimate = office.make({office.item(): 1}, day=event_day)

    assert follow_ups(office, estimate) == [(on(call_on), "", None)]


def test_follow_1_a_booking_made_at_once_gets_none(office):
    assert follow_ups(office, office.booked({office.item(): 1})) == []


def test_follow_1_an_estimate_has_at_most_one_open_follow_up_by_postgresql(office):
    estimate = office.make({office.item(): 1})

    with pytest.raises(IntegrityError), transaction.atomic():
        FollowUpFactory(branch=office.branch, booking=estimate)


def test_follow_2_a_call_closes_this_follow_up_and_opens_the_next(office):
    estimate = office.make({office.item(): 1})

    follow_up, saved_now = call(
        office, estimate, 17, now=at(14, 11), said=" They ask  their father "
    )

    assert saved_now
    assert follow_up.call_on == on(17)
    assert follow_ups(office, estimate) == [
        (on(14), "They ask their father", at(14, 11)),
        (on(17), "", None),
    ]
    done = FollowUp.objects.for_business(office.business).get(done_at__isnull=False)
    assert done.done_by == office.person


def test_follow_2_the_same_form_sent_twice_opens_one(office):
    estimate, key = office.make({office.item(): 1}), uuid.uuid7()

    first, saved_now = call(office, estimate, 17, key=key, said="Later")
    second, saved_again = call(office, estimate, 17, key=key, said="Later")

    assert (saved_now, saved_again, second) == (True, False, first)
    assert len(follow_ups(office, estimate)) == 2
    # The key of one estimate's follow-up is nothing on another one.
    with pytest.raises(Http404):
        call(office, office.make({office.item(): 1}), 17, key=key)


@pytest.mark.parametrize("day", [11, 21])
def test_follow_2_the_next_call_is_from_today_to_the_event(office, day):
    estimate = office.make({office.item(): 1}, day=20)

    with pytest.raises(ValidationError) as refused:
        call(office, estimate, day)

    assert list(refused.value.message_dict) == ["call_on"]
    assert follow_ups(office, estimate) == [(on(14), "", None)]
    assert call(office, estimate, 12)[1]
    assert call(office, estimate, 20)[1]


def test_follow_3_the_calls_due_come_oldest_first_with_what_was_said_last(office):
    first, second, later = (office.make({office.item(): 1}, day=30) for _ in range(3))
    call(office, second, 13, said="Ask on Sunday")
    call(office, first, 14, said="Too early")
    call(office, first, 15, now=at(14), said="They still think")
    call(office, later, 16)

    assert due(office) == []
    assert due(office, at(13)) == [second.number]
    assert due(office, at(15)) == [second.number, first.number]
    assert [one.last_said for one in calls_due(*office.place, at(15))] == [
        "Ask on Sunday",
        "They still think",
    ]


def test_follow_3_the_calls_of_a_long_list_come_with_one_query(office, django_assert_num_queries):
    for _ in range(4):
        office.make({office.item(): 1})
    Office().make({}, borrowed={uuid.uuid7(): {"name": "A", "lender": "B", "pieces": 1, "rent": 1}})

    with django_assert_num_queries(1):
        calls = calls_due(*office.place, at(14))
        assert [call.booking.customer.name for call in calls] == [office.customer.name] * 4


@pytest.mark.parametrize("act", ["book", "cancel"])
def test_follow_4_booking_or_cancelling_it_closes_its_follow_up(office, act):
    estimate = office.make({office.item(): 1})

    getattr(office, act)(estimate, now=at(13, 9))

    assert follow_ups(office, estimate) == [(on(14), "", at(13, 9))]
    assert due(office, at(15)) == []
    with pytest.raises(ValidationError):
        call(office, estimate, 16)


def test_follow_5_an_estimate_whose_date_has_passed_leaves_the_calls(office):
    estimate = office.make({office.item(): 1}, day=20)

    assert due(office, at(20, 23, 59)) == [estimate.number]
    assert due(office, at(21)) == []
    assert not estimate.date_has_passed(at(20, 23, 59))
    assert estimate.date_has_passed(at(21))


def test_follow_1_an_event_that_moves_nearer_brings_its_call_forward(office):
    """Or the call would come after the event, when nobody sees it (FOLLOW-5)."""
    estimate = office.make({office.item(): 1}, day=30)
    call(office, estimate, 28)

    office.change(estimate, changes={"first_day": on(25)})

    assert follow_ups(office, estimate)[-1] == (on(25), "", None)
    office.change(estimate, changes={"first_day": on(29)})
    assert follow_ups(office, estimate)[-1] == (on(25), "", None)
