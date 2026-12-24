"""A new expected back time for a load that is Out (docs/rules/godown.md, GODOWN-10;
docs/rules/availability.md, AVAIL-13 and AVAIL-15; ROLE-45), its service and its box.

It is Saturday 12 December 2026, 10 in the morning.
"""

import re

import pytest
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import BookingChange, Status
from apps.bookings.selectors import left_short
from apps.bookings.services import PiecesShort, give_time_back
from apps.bookings.tests.conftest import NOW, Office, at
from apps.bookings.tests.factories import move_to
from apps.core.tests.page_reader import boxes_of
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

IN_A_BOX = {"HX-Request": "true"}


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish")


@pytest.fixture
def late(office, dish):
    """A load that was due back on Thursday, with 8 of the 10 dishes."""
    return office.out({dish: 8}, at(7, 9), at(10, 11))


def give(office, booking, back_at, now=NOW):
    return give_time_back(*office.place, booking.pk, office.person, back_at=back_at, now=now)


# The rule


def test_godown_10_a_load_that_is_out_gets_a_new_time_back_and_it_is_kept(office, late):
    saved = give(office, late, at(13, 9))

    assert office.saved(late).back_at == saved.back_at == at(13, 9)
    (row,) = BookingChange.objects.for_business(office.business).filter(booking=late)
    assert (row.was(), row.is_now(), row.made_by) == (at(10, 11), at(13, 9), office.person)


def test_avail_15_it_is_never_refused_and_the_bookings_it_leaves_short_are_named(office, dish):
    out = office.out({dish: 8}, at(11, 9), at(13, 9))
    far = office.trip({dish: 9}, at(16, 14), at(17, 9))
    near = office.trip({dish: 5}, at(13, 14), at(14, 9))
    enough = office.trip({dish: 2}, at(15, 14), at(16, 9))
    assert left_short(*office.place, out, NOW, before={}) == []

    give(office, out, at(17, 9))

    found = left_short(*office.place, out, NOW, before={})
    assert [(one.booking, one.pieces) for one in found] == [(near, 3), (far, 7)]
    assert office.short(enough) == {}
    # An estimate promises nothing, so none is named.
    office.make({dish: 10}, day=16)
    assert len(left_short(*office.place, out, NOW, before={})) == 2


def test_avail_15_one_that_is_short_through_somebody_else_is_not_named(office, dish):
    tray = office.item(5, name="Tray")
    out = office.out({tray: 1}, at(11, 9), at(13, 9))
    office.booked({dish: 8}, day=20)
    other = office.booked({dish: 2, tray: 4}, day=20)
    dish_change = office.out({dish: 1}, at(11, 9), at(13, 9))
    give(office, dish_change, at(25, 9))

    give(office, out, at(25, 9))

    assert office.short(other)
    assert left_short(*office.place, out, NOW, before={}) == []


def test_avail_14_a_time_that_has_passed_would_hold_them_longer_so_it_is_refused(office, late):
    for passed in (at(12, 9), at(10, 11)):
        with pytest.raises(ValidationError) as refused:
            give(office, late, passed)
        assert set(refused.value.message_dict) == {"back_at"}

    assert office.saved(late).back_at == at(10, 11)


def test_avail_13_then_the_booking_that_waited_is_booked(office, dish, late):
    waits = office.trip({dish: 9}, at(14, 9), at(15, 9), booked=False)
    with pytest.raises(PiecesShort) as refused:
        office.book(waits)
    # The late load is named first.
    assert refused.value.short[0].holders[0].booking == late.pk

    give(office, late, at(13, 9))

    assert office.book(waits)[1]


@pytest.mark.parametrize("status", [Status.BOOKED, Status.BACK])
def test_role_45_only_a_load_that_is_out_gets_one(office, dish, status):
    booking = office.booked({dish: 1})
    if status == Status.BACK:
        move_to(booking, status, NOW)

    with pytest.raises(ValidationError) as refused:
        give(office, booking, at(28, 9))

    assert "not Out any more" in refused.value.messages[0]
    assert office.saved(booking).back_at == booking.back_at


def test_a_load_of_another_business_is_not_found(office, late):
    with pytest.raises(Http404):
        give(Office(), late, at(13, 9))


# The box


@pytest.fixture
def that_morning(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def godown_manager(client, office, that_morning):
    member = MembershipFactory(branch=office.branch, role=Role.GODOWN_MANAGER)
    client.force_login(member.user)


def box_of(booking, opened_from=None):
    address = reverse("bookings:time_back", args=[booking.pk])
    return f"{address}?for={opened_from.pk}" if opened_from else address


def page_of(booking):
    return reverse("bookings:booking", args=[booking.pk])


def notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


@pytest.mark.usefixtures("godown_manager")
def test_godown_10_the_box_says_who_it_leaves_short(client, office, dish):
    out = office.out({dish: 8}, at(11, 9), at(13, 9, 15))
    waits = office.trip({dish: 9}, at(20, 9), at(21, 9))
    box = client.get(box_of(out), headers=IN_A_BOX).text
    assert boxes_of(box, "time-back")["back_at"] == "2026-12-13T09:15"

    answer = client.post(box_of(out), {"back_at": "2026-12-20T18:30"}, headers=IN_A_BOX)

    assert answer["HX-Redirect"] == page_of(out)
    assert notices(answer) == [
        f"Saved. Booking {out.number} is expected back on Sun 20 Dec, 6:30 PM.",
        f"Short now: {waits.customer.name}, booking {waits.number} (7 pieces).",
    ]


@pytest.mark.usefixtures("godown_manager")
def test_the_box_of_a_late_load_opens_with_the_usual_time_of_tomorrow(client, late):
    box = client.get(box_of(late), headers=IN_A_BOX).text

    assert boxes_of(box, "time-back")["back_at"] == "2026-12-13T11:00"


@pytest.mark.usefixtures("godown_manager")
@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("", "Pick the day and the time."),
        ("soon", "Pick the day and the time."),
        ("2026-12-12T09:00", "This time has passed. Type the new time back."),
        ("0001-01-01T00:00", "The time back must be after the setup."),
        ("9999-12-31T23:59", "This is more than two years ahead."),
        ("2029-01-01T09:00", "This is more than two years ahead."),
    ],
)
def test_a_time_that_cannot_be_is_said_beside_its_box(client, office, late, typed, said):
    refused = client.post(box_of(late), {"back_at": typed}, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert said in refused.text
    assert office.saved(late).back_at == at(10, 11)


@pytest.mark.usefixtures("godown_manager")
def test_one_that_is_not_out_has_no_box(client, office, dish, late):
    waits = office.make({dish: 9})
    move_to(late, Status.BACK, NOW)

    assert client.get(box_of(late)).url == page_of(late)
    # Opened from another booking, it leads back there: its pieces are free now.
    assert client.get(box_of(late, waits)).url == page_of(waits)
    refused = client.post(box_of(late), {"back_at": "2026-12-20T18:30"})
    assert refused.status_code == 422
    assert "It is not Out any more" in refused.text


def test_avail_13_a_booking_that_waits_for_a_late_load_leads_to_its_new_time(
    client, office, dish, late, that_morning
):
    member = MembershipFactory(branch=office.branch, role=Role.OFFICE_STAFF)
    client.force_login(member.user)
    waits = office.trip({dish: 9}, at(14, 9), at(15, 9), booked=False)

    html = client.get(page_of(waits)).text
    (door,) = set(re.findall(r'href="([^"]+time-back[^"]*)"', html))
    assert door == box_of(late, waits)
    box = client.get(door, headers=IN_A_BOX).text
    assert re.search(rf'href="{page_of(waits)}"[^>]*data-box-close', box)
    answer = client.post(door, {"back_at": "2026-12-13T09:00"}, headers=IN_A_BOX)

    # Back to the booking that waited, which looks again.
    assert answer["HX-Redirect"] == page_of(waits)
    assert "Every piece is free for this trip." in client.get(page_of(waits)).text


@pytest.mark.usefixtures("godown_manager")
@pytest.mark.parametrize("named", ["", "not-a-key", "0193b0a0-0000-7000-8000-000000000000"])
def test_a_booking_that_cannot_be_in_the_address_changes_nothing(client, late, named):
    answer = client.post(
        f"{box_of(late)}?for={named}", {"back_at": "2026-12-20T18:30"}, headers=IN_A_BOX
    )

    assert answer["HX-Redirect"] == page_of(late)


def test_role_45_the_accountant_has_no_such_door(client, office, dish, late, that_morning):
    member = MembershipFactory(branch=office.branch, role=Role.ACCOUNTANT)
    client.force_login(member.user)
    waits = office.make({dish: 9}, day=20)

    assert "time-back" not in client.get(page_of(waits)).text
    assert client.get(box_of(late)).status_code == 403
