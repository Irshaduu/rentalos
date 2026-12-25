"""Changing an estimate or a booking, and what is kept of it (docs/rules/bookings.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.http import Http404

from apps.bookings import services
from apps.bookings.models import BookingChange, Status, What
from apps.bookings.selectors import booking_changes, lines_of
from apps.bookings.services import ChangedMeanwhile, Edit
from apps.bookings.tests.conftest import NOW, Office, at, on
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.customers.tests.factories import CustomerFactory
from apps.stock.services import edit_item

pytestmark = pytest.mark.django_db

BORROWED = {
    "name": "Chocolate fountain",
    "lender": "Another event group",
    "pieces": 1,
    "rent": Decimal("2500.00"),
    "cost": Decimal("1500.00"),
}


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.00"))


@pytest.fixture
def booking(office, dish):
    return office.booked({dish: 4})


def kept(office, booking, *, with_money=True):
    """What the page shows of the changes: (what, was, is now)."""
    changes = booking_changes(*office.place, booking, with_money=with_money)
    return [(change.what, change.was(), change.is_now()) for change in changes]


# What can be changed


@pytest.mark.parametrize("booked", [False, True])
def test_book_15_an_estimate_and_a_booking_can_be_changed_in_everything(office, dish, booked):
    booking = office.make({dish: 4}, booked=booked)
    tray = office.item(10, name="Tray")
    changes = {
        "customer": CustomerFactory(business=office.business),
        "event": "Nikah",
        "first_day": on(22),
        "last_day": on(23),
        "venue": VenueFactory(business=office.business),
        "loading_at": at(21, 8),
        "setup_at": at(21, 10),
        "back_at": at(24, 9),
        "site_manager": "Sample Manager",
        "service_staff": 8,
        "contact_name": "Sample Uncle",
        "contact_phone": "+919000000001",
        "note": "They pay after the event",
        "for_godown": "Bring the long table",
    }

    changed, any_change = office.change(
        booking, changes=changes, pieces={dish.pk: Edit(4, 6), tray.pk: Edit(0, 2)}
    )

    assert any_change
    saved = office.saved(changed)
    assert {box: getattr(saved, box) for box in changes} == changes
    assert office.lines(saved) == {"Dish": 6, "Tray": 2}
    assert saved.status == booking.status
    # Every box a person types is in this test.
    assert len(kept(office, booking)) == len(changes) + 2


#: What of the event's details can still change once it is Out, typed by hand from BOOK-15.
ONCE_OUT = {
    "event": "Nikah",
    "site_manager": "Shaji",
    "service_staff": 12,
    "contact_name": "Sample Uncle",
    "contact_phone": "+919000000003",
    "note": "They pay after the event",
    "for_godown": "Bring the long table",
    "back_at": at(22, 9),
}


@pytest.mark.parametrize("status", [Status.OUT, Status.BACK, Status.BILLED])
def test_book_15_what_can_still_change_by_where_it_is(office, booking, dish, status):
    move_to(booking, status, at(19, 14))
    may_change = {
        Status.OUT: set(ONCE_OUT),
        Status.BACK: set(ONCE_OUT) - {"back_at"},
        Status.BILLED: set(),
    }[status]
    every = ONCE_OUT | {
        "customer": CustomerFactory(business=office.business),
        "first_day": on(21),
        "last_day": on(21),
        "venue": VenueFactory(business=office.business),
        "loading_at": at(19, 15),
        "setup_at": at(19, 17),
    }

    changed = set()
    for box, value in every.items():
        try:
            changed |= {box} if office.change(booking, changes={box: value})[1] else set()
        except ValidationError as refused:
            word = booking.get_status_display()
            assert refused.messages == [f"It is {word} now, so this cannot be changed."]

    assert changed == may_change
    assert {what for what, _was, _is_now in kept(office, booking)} == may_change


@pytest.mark.parametrize("status", [Status.BACK, Status.BILLED])
def test_book_15_once_it_is_back_its_pieces_never_change(office, booking, dish, status):
    move_to(booking, status, at(19, 14))

    for pieces in (3, 5):
        with pytest.raises(ValidationError):
            office.change(booking, pieces={dish.pk: Edit(4, pieces)})
    with pytest.raises(ValidationError):
        office.change(booking, borrowed={uuid.uuid7(): Edit({}, BORROWED)})

    assert office.lines(booking) == {"Dish": 4}
    assert kept(office, booking) == []


@pytest.mark.parametrize("status", [Status.OUT, Status.BACK, Status.BILLED])
def test_book_15_of_a_borrowed_item_that_left_only_its_cost_can_change(office, dish, status):
    key = uuid.uuid7()
    booking = office.booked({dish: 4}, borrowed={key: BORROWED})
    move_to(booking, Status.OUT, NOW)
    if status != Status.OUT:
        move_to(booking, status, NOW)

    def change(box, value):
        return office.change(booking, borrowed={key: Edit({box: BORROWED[box]}, {box: value})})

    assert change("cost", Decimal("1200.00"))[1]
    for box, value in {"name": "Ice stand", "lender": "Them", "rent": Decimal(1)}.items():
        with pytest.raises(ValidationError, match="cannot be changed"):
            change(box, value)
    # More of it for a second trip is a borrowed item of its own.
    for pieces in (0, 2):
        with pytest.raises(ValidationError, match="cannot be changed"):
            change("pieces", pieces)


def test_book_15_a_borrowed_item_added_for_a_second_trip_can_change_until_it_leaves(office, dish):
    key = uuid.uuid7()
    booking = move_to(office.booked({dish: 4}), Status.OUT, NOW)

    assert office.change(booking, borrowed={key: Edit({}, BORROWED)})[1]
    changed = {"name": "Ice stand", "pieces": 0}
    was = {"name": BORROWED["name"], "pieces": 1}

    assert office.change(booking, borrowed={key: Edit(was, changed)})[1]


def test_avail_15_a_later_time_back_once_it_is_out_is_never_refused_for_another_booking(office):
    dish = office.item(10)
    out = office.out({dish: 8}, at(12, 9), at(14, 9))
    other = office.trip({dish: 8}, at(15, 9), at(16, 9))

    assert office.change(out, changes={"back_at": at(15, 12), "note": "They keep it"})[1]

    assert office.short(other) == {dish.name: 6}


def test_book_22_a_cancelled_one_is_never_opened_again(office, booking):
    office.cancel(booking)

    with pytest.raises(ValidationError):
        office.change(booking, changes={"event": "Nikah"})
    with pytest.raises(ValidationError) as refused:
        office.book(booking)

    assert refused.value.messages == ["It is cancelled. Make a copy of it."]
    assert office.saved(booking).status == Status.CANCELLED


def test_a_change_goes_through_the_same_checks_as_a_new_one(office, dish, booking):
    def refused_boxes(**what):
        with pytest.raises(ValidationError) as refused:
            office.change(booking, **what)
        return set(refused.value.message_dict)

    assert refused_boxes(changes={"event": " "}) == {"event"}
    assert refused_boxes(changes={"venue": None}) == {"venue"}
    assert refused_boxes(changes={"last_day": on(19)}) == {"last_day"}
    assert refused_boxes(changes={"first_day": on(12 + 731)}) == {"first_day"}
    assert refused_boxes(pieces={dish.pk: Edit(4, 0)}) == {NON_FIELD_ERRORS}
    assert kept(office, booking) == []
    assert office.lines(booking) == {"Dish": 4}


def test_venue_2_another_customer_never_gets_the_home_of_the_first_one(office, dish):
    home = VenueFactory(business=office.business, customer=office.customer)
    booking = office.booked({dish: 1}, venue=home)
    other = CustomerFactory(business=office.business)

    with pytest.raises(ValidationError) as refused:
        office.change(booking, changes={"customer": other})

    assert set(refused.value.message_dict) == {"venue"}
    assert office.change(booking, changes={"customer": other, "venue": office.venue})[1]


def test_a_booking_of_another_business_or_branch_is_not_found(office, booking):
    elsewhere = Office()

    for act in (elsewhere.change, elsewhere.book, elsewhere.cancel):
        with pytest.raises(Http404):
            act(booking)


# The times move with the event


def test_book_4_every_time_moves_with_the_event(office, booking):
    office.change(booking, changes={"first_day": on(25)})

    saved = office.saved(booking)
    assert (saved.first_day, saved.last_day) == (on(25), on(25))
    assert (saved.loading_at, saved.setup_at, saved.back_at) == (at(24, 14), at(24, 16), at(26, 11))
    assert [what for what, _was, _now in kept(office, booking)] == [
        What.FIRST_DAY,
        What.LAST_DAY,
        What.LOADING,
        What.SETUP,
        What.BACK,
    ]


def test_book_4_what_the_page_showed_is_what_is_saved(office, dish):
    """The event begins a day later and ends on the same day. The caller passes the last day and
    the times too, though nobody touched them, or they would move with the first day."""
    booking = office.booked({dish: 4}, first_day=on(20), last_day=on(22))
    shown = {box: getattr(booking, box) for box in ("last_day", "loading_at", "setup_at")}

    office.change(booking, changes=shown | {"first_day": on(21), "back_at": booking.back_at})

    saved = office.saved(booking)
    assert (saved.first_day, saved.last_day, saved.back_at) == (on(21), on(22), at(23, 11))
    assert kept(office, booking) == [(What.FIRST_DAY, on(20), on(21))]


@pytest.mark.parametrize("booked", [False, True])
def test_book_3_a_saved_one_is_never_moved_to_a_day_that_has_passed(office, dish, booked):
    booking = office.make({dish: 1}, booked=booked)

    with pytest.raises(ValidationError) as refused:
        office.change(booking, changes={"first_day": on(11), "back_at": at(13, 11)})

    assert refused.value.message_dict["first_day"] == ["This day has passed."]
    # Today is no such day.
    times = {"loading_at": at(12, 11), "setup_at": at(12, 12), "back_at": at(13, 11)}
    assert office.change(booking, changes={"first_day": on(12), "last_day": on(12), **times})[1]


def test_book_3_one_whose_day_has_passed_can_still_be_changed(office, dish):
    booking = office.make({dish: 1}, day=13)

    assert office.change(booking, changes={"note": "They called"}, now=at(15, 10))[1]


# How long it can be


def test_book_25_two_people_never_add_more_than_it_holds(office, booking, monkeypatch):
    monkeypatch.setattr(services, "MOST_ITEMS", 2)
    monkeypatch.setattr(services, "MOST_BORROWED", 1)
    tray, vase = (office.item(10, name=name) for name in ("Tray", "Vase"))
    # Both pages were opened with only the dishes.
    office.change(booking, pieces={tray.pk: Edit(0, 1)})
    office.change(booking, borrowed={uuid.uuid7(): Edit({}, BORROWED)})

    for one_more, said in (
        ({"pieces": {vase.pk: Edit(0, 1)}}, "One estimate holds at most 300 items."),
        (
            {"borrowed": {uuid.uuid7(): Edit({}, BORROWED)}},
            "One estimate holds at most 30 borrowed items.",
        ),
    ):
        with pytest.raises(ValidationError) as refused:
            office.change(booking, **one_more)
        assert refused.value.messages == [said]

    assert office.lines(booking) == {"Dish": 4, "Tray": 1}
    # One that is taken off makes room.
    office.change(booking, pieces={tray.pk: Edit(1, 0), vase.pk: Edit(0, 1)})
    assert office.lines(booking) == {"Dish": 4, "Tray": 0, "Vase": 1}


# Two people on one booking


def test_book_16_two_people_who_change_different_things_keep_both(office, dish, booking):
    tray = office.item(10, name="Tray")

    # Both pages were opened with 4 dishes, no tray and no manager.
    office.change(booking, changes={"site_manager": "Sample Manager"})
    office.change(booking, pieces={dish.pk: Edit(4, 6)})
    office.change(booking, changes={"note": "Two gates"}, pieces={tray.pk: Edit(0, 3)})

    saved = office.saved(booking)
    assert (saved.site_manager, saved.note) == ("Sample Manager", "Two gates")
    assert office.lines(booking) == {"Dish": 6, "Tray": 3}


def test_book_16_when_both_changed_one_box_of_the_details_the_later_one_stays(office, booking):
    # Both pages were opened with Wedding.
    office.change(booking, changes={"event": "Nikah"}, now=at(12, 10))
    office.change(booking, changes={"event": "Reception"}, now=at(12, 11))

    assert office.saved(booking).event == "Reception"
    assert kept(office, booking) == [
        (What.EVENT, "Nikah", "Reception"),
        (What.EVENT, "Wedding", "Nikah"),
    ]


def test_book_16_when_both_changed_one_line_neither_is_saved_by_guess(office, dish, booking):
    tray = office.item(10, name="Tray")
    office.change(booking, pieces={dish.pk: Edit(4, 6), tray.pk: Edit(0, 1)})

    with pytest.raises(ChangedMeanwhile) as refused:
        office.change(
            booking,
            changes={"note": "Two gates"},
            pieces={dish.pk: Edit(4, 7), tray.pk: Edit(0, 2)},
        )

    # It says what is there now, and nothing of this save went in.
    assert refused.value.messages == [
        "Dish: somebody else changed it meanwhile. It is 6 now.",
        "Tray: somebody else changed it meanwhile. It is 1 now.",
    ]
    assert [line.item for line in refused.value.there] == [dish, tray]
    assert office.lines(booking) == {"Dish": 6, "Tray": 1}
    assert office.saved(booking).note == ""


def test_book_16_a_line_that_somebody_took_off_meanwhile_is_said_too(office, booking, dish):
    tray = office.item(10, name="Tray")
    office.change(booking, pieces={tray.pk: Edit(0, 1), dish.pk: Edit(4, 0)})

    with pytest.raises(ChangedMeanwhile) as refused:
        office.change(booking, pieces={dish.pk: Edit(4, 7)})

    assert refused.value.messages == ["Dish: somebody else changed it meanwhile. It is 0 now."]


def test_book_16_two_people_who_typed_the_same_agree(office, booking, dish):
    office.change(booking, pieces={dish.pk: Edit(4, 6)})

    _booking, any_change = office.change(booking, pieces={dish.pk: Edit(4, 6)})

    assert not any_change
    assert office.lines(booking) == {"Dish": 6}


def test_book_14_a_change_sent_twice_is_kept_once(office, booking):
    first = office.change(booking, changes={"first_day": on(25), "event": "Nikah"})
    second = office.change(booking, changes={"first_day": on(25), "event": "Nikah"})

    assert (first[1], second[1]) == (True, False)
    assert len(kept(office, booking)) == 6


# What is kept


def test_book_17_every_change_is_kept_with_who_when_what_it_was_and_is(office, booking, dish):
    hall = VenueFactory(business=office.business, name="Grand Hall", town="Sample Town")
    pearl = CustomerFactory(business=office.business, name="Pearl Events", place="")
    before = office.saved(booking)
    changes = {"service_staff": 8, "venue": hall, "back_at": at(21, 18), "customer": pearl}

    office.change(booking, now=at(13, 9), changes=changes, pieces={dish.pk: Edit(4, 6)})
    office.change(booking, now=at(14, 9), changes={"last_day": on(21), "back_at": at(22, 9)})

    # The newest save first, each in the order of its form. A value comes back as what it was.
    assert kept(office, booking) == [
        (What.LAST_DAY, on(20), on(21)),
        (What.BACK, at(21, 18), at(22, 9)),
        (What.CUSTOMER, before.customer.name_and_place, "Pearl Events"),
        (What.VENUE, str(before.venue), "Grand Hall, Sample Town"),
        (What.BACK, at(21, 11), at(21, 18)),
        (What.SERVICE_STAFF, 0, 8),
        (What.PIECES, 4, 6),
    ]
    changes = booking_changes(*office.place, booking, with_money=True)
    assert {change.made_by for change in changes} == {office.person}
    assert {change.made_at for change in changes} == {at(13, 9), at(14, 9)}
    assert [change.item for change in changes if change.item] == [dish]


def test_book_17_a_save_that_changes_nothing_keeps_nothing(office, booking):
    same = {"event": "Wedding", "loading_at": booking.loading_at, "venue": booking.venue}

    _booking, any_change = office.change(booking, changes=same)

    assert not any_change
    assert not BookingChange.objects.for_business(office.business).exists()


def test_book_17_a_refused_change_keeps_nothing(office, booking, dish):
    with pytest.raises(ValidationError):
        office.change(booking, changes={"note": "Two gates"}, pieces={dish.pk: Edit(4, 11)})

    assert kept(office, booking) == []
    assert (office.saved(booking).note, office.lines(booking)) == ("", {"Dish": 4})


def test_book_17_the_changes_of_many_rows_come_with_one_query(
    office, booking, dish, django_assert_num_queries
):
    for pieces in range(4, 9):
        office.change(booking, pieces={dish.pk: Edit(pieces, pieces + 1)})

    with django_assert_num_queries(1):
        rows = booking_changes(*office.place, booking, with_money=False)
        assert [(str(row.item), row.made_by.first_name) for row in rows] == [
            ("Dish", office.person.first_name)
        ] * 5


# A line taken off


def test_book_18_an_item_taken_off_stays_with_0_pieces_and_shows_on_no_list(office, booking, dish):
    tray = office.item(10, name="Tray")
    office.change(booking, pieces={tray.pk: Edit(0, 2), dish.pk: Edit(4, 0)})

    assert office.lines(booking) == {"Dish": 0, "Tray": 2}
    assert [line.item for line in lines_of(*office.place, [booking])] == [tray]
    # Its pieces are free again at once.
    assert office.booked({dish: 10})


def test_book_7_an_item_put_back_takes_the_rent_of_today(office, booking, dish):
    tray = office.item(10)
    office.change(booking, pieces={dish.pk: Edit(4, 0), tray.pk: Edit(0, 1)})
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("250.00")})

    office.change(booking, now=at(13), pieces={dish.pk: Edit(0, 3), tray.pk: Edit(1, 2)})

    rents = {line.item: line.rent for line in lines_of(*office.place, [booking])}
    assert rents[dish] == Decimal("250.00")
    assert kept(office, booking)[:2] == [
        (What.RENT, Decimal("180.00"), Decimal("250.00")),
        (What.PIECES, 0, 3),
    ]
    # A role that sees no money is not told of a rent (ROLE-18).
    assert What.RENT not in {row[0] for row in kept(office, booking, with_money=False)}


def test_book_7_more_pieces_of_a_line_keep_its_own_rent(office, booking, dish):
    edit_item(office.business, dish.pk, office.person, changes={"rent": Decimal("250.00")})

    office.change(booking, pieces={dish.pk: Edit(4, 6)})

    (line,) = lines_of(*office.place, [booking])
    assert (line.pieces, line.rent) == (6, Decimal("180.00"))


def test_an_item_of_another_business_is_never_added(office, booking):
    with pytest.raises(Http404):
        office.change(booking, pieces={Office().item().pk: Edit(0, 1)})


def test_only_what_a_person_types_can_be_changed(office, booking):
    for box in ("status", "number", "sent_on"):
        with pytest.raises(ValueError, match=box):
            office.change(booking, changes={box: 1})
    with pytest.raises(ValueError, match="booking"):
        office.change(booking, borrowed={uuid.uuid7(): Edit({}, {"pieces": 1, "booking": booking})})
    assert office.saved(booking).status == Status.BOOKED


def test_the_moment_of_a_change_is_the_one_given(office, booking):
    office.change(booking, now=NOW, changes={"event": "Nikah"})

    (change,) = booking_changes(*office.place, booking, with_money=True)
    assert (change.made_at, str(change)) == (NOW, "Event: Wedding, Nikah")
