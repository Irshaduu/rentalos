"""Items borrowed from another event group for one booking (docs/rules/bookings.md).

It is Saturday 12 December 2026, 10 in the morning.
"""

import uuid
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.http import Http404

from apps.bookings.models import What
from apps.bookings.selectors import (
    booking_changes,
    borrow_what_is_short,
    borrowed_of,
    lines_of,
    rent_and_cost,
)
from apps.bookings.services import ChangedMeanwhile, Edit
from apps.stock.selectors import pieces_owned

pytestmark = pytest.mark.django_db

FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another group",
    "pieces": 2,
    "rent": Decimal("900.00"),
    "cost": Decimal("600.00"),
}


@pytest.fixture
def key():
    return uuid.uuid7()


@pytest.fixture
def booking(office, key):
    """A booking of 4 dishes and 2 borrowed fountains."""
    dish = office.item(10, name="Dish", rent=Decimal("180.00"))
    return office.booked({dish: 4}, borrowed={key: FOUNTAIN})


def borrowed(office, booking):
    return [
        {box: getattr(one, box) for box in FOUNTAIN} for one in borrowed_of(*office.place, booking)
    ]


def test_borrow_1_a_borrowed_item_is_a_line_on_one_booking(office, booking):
    assert borrowed(office, booking) == [FOUNTAIN]


def test_borrow_1_its_cost_may_be_not_known_yet_and_the_rest_is_needed(office):
    no_cost = {box: value for box, value in FOUNTAIN.items() if box != "cost"}
    assert borrowed(office, office.make({}, borrowed={uuid.uuid7(): no_cost})) == [
        FOUNTAIN | {"cost": None}
    ]

    for box, empty in (("name", " "), ("lender", ""), ("rent", Decimal("0"))):
        with pytest.raises(ValidationError) as refused:
            office.make({}, borrowed={uuid.uuid7(): FOUNTAIN | {box: empty}})
        assert list(refused.value.message_dict) == [box]


def test_borrow_1_it_can_be_added_changed_and_taken_off_later(office, booking, key):
    new = uuid.uuid7()
    arch = FOUNTAIN | {"name": "Arch"}

    office.change(booking, borrowed={key: Edit({"pieces": 2}, {"pieces": 3}), new: Edit({}, arch)})
    assert borrowed(office, booking) == [FOUNTAIN | {"pieces": 3}, arch]
    # Both are kept, the new one too (BOOK-17).
    changes = booking_changes(*office.place, booking, with_money=False)
    assert [(one.borrowed.name, one.what, one.was(), one.is_now()) for one in changes] == [
        ("Fountain", What.PIECES, 2, 3),
        ("Arch", What.PIECES, 0, 2),
    ]

    # Sent again, it changes nothing more.
    _booking, any_change = office.change(booking, borrowed={new: Edit({}, arch)})
    assert not any_change
    # Taken off, it stays with 0 pieces and shows nowhere (BOOK-18).
    office.change(booking, borrowed={new: Edit({"pieces": 2}, {"pieces": 0})})
    assert borrowed(office, booking) == [FOUNTAIN | {"pieces": 3}]


@pytest.mark.parametrize(
    ("box", "empty"), [("name", " "), ("lender", ""), ("rent", Decimal("0")), ("rent", None)]
)
def test_borrow_1_a_saved_one_never_loses_its_name_whose_it_is_or_its_rent(
    office, booking, key, box, empty
):
    with pytest.raises(ValidationError) as refused:
        office.change(booking, borrowed={key: Edit({box: FOUNTAIN[box]}, {box: empty})})

    assert list(refused.value.message_dict) == [box]
    assert borrowed(office, booking) == [FOUNTAIN]
    assert booking_changes(*office.place, booking, with_money=True) == []


def test_book_18_a_borrowed_line_with_no_pieces_is_never_added(office, booking):
    empty = {uuid.uuid7(): Edit({}, {"name": "", "lender": "", "pieces": 0, "rent": None})}

    _booking, any_change = office.change(booking, borrowed=empty)

    assert not any_change


def test_borrow_1_the_borrowed_item_of_another_booking_is_never_changed(office, key, booking):
    other = office.make({}, borrowed={uuid.uuid7(): FOUNTAIN})

    with pytest.raises(Http404):
        office.change(other, borrowed={key: Edit({}, FOUNTAIN | {"pieces": 9})})

    assert borrowed(office, booking) == [FOUNTAIN]


def test_borrow_2_it_is_never_stock_and_never_changes_what_is_available(office, booking):
    dish = lines_of(*office.place, [booking])[0].item

    assert pieces_owned(*office.place, [dish]) == {dish.pk: 10}
    assert office.look(booking).short == []
    assert [one.line.item for one in office.look(booking).lines] == [dish]


def test_borrow_5_a_short_line_is_made_whole_with_just_the_pieces_that_are_missing(office):
    dish = office.item(10, name="Dish", rent=Decimal("180.00"))
    office.booked({dish: 8})
    estimate = office.make({dish: 5})
    (short,) = office.look(estimate).short

    stay, boxes = borrow_what_is_short(short.line.item, short.line.rent, short.look)
    assert (stay, boxes) == (2, {"name": "Dish", "pieces": 3, "rent": Decimal("180.00")})

    office.change(
        estimate,
        pieces={dish.pk: Edit(5, stay)},
        borrowed={uuid.uuid7(): Edit({}, boxes | {"lender": "Another group"})},
    )

    # No longer short, and each piece is charged once.
    assert office.book(estimate)[1]
    lines, theirs = lines_of(*office.place, [estimate]), borrowed_of(*office.place, estimate)
    assert rent_and_cost(lines, theirs).rent == 5 * Decimal("180.00")


def test_borrow_6_its_cost_leaves_what_is_left_of_the_rent(office, booking):
    unknown = FOUNTAIN | {"name": "Arch", "pieces": 1, "cost": None}
    office.change(booking, borrowed={uuid.uuid7(): Edit({}, unknown)})

    money = rent_and_cost(lines_of(*office.place, [booking]), borrowed_of(*office.place, booking))

    # 4 dishes at 180, 2 fountains and an arch at 900. The fountains cost 600 each.
    assert (money.rent, money.cost, money.left) == (3420, 1200, 2220)
    assert [one.name for one in money.cost_not_known] == ["Arch"]
    assert money.knows_a_cost


def test_borrow_6_a_role_that_sees_no_money_reads_no_rent_and_no_cost(office, booking, key):
    office.change(
        booking,
        borrowed={key: Edit(FOUNTAIN, FOUNTAIN | {"pieces": 3, "rent": 950, "cost": 650})},
    )

    def told(with_money):
        changes = booking_changes(*office.place, booking, with_money=with_money)
        return [(change.what, change.borrowed.name) for change in changes]

    assert told(with_money=False) == [(What.PIECES, "Fountain")]
    assert told(with_money=True) == [
        (What.PIECES, "Fountain"),
        (What.RENT, "Fountain"),
        (What.COST, "Fountain"),
    ]


def test_book_16_two_people_on_one_borrowed_item(office, booking, key):
    # Different boxes of it: both stay.
    office.change(booking, borrowed={key: Edit({"cost": FOUNTAIN["cost"]}, {"cost": Decimal(500)})})
    office.change(booking, borrowed={key: Edit({"pieces": 2}, {"pieces": 3})})
    assert borrowed(office, booking) == [FOUNTAIN | {"pieces": 3, "cost": 500}]

    # The same box: neither is saved by guess.
    with pytest.raises(ChangedMeanwhile) as refused:
        office.change(booking, borrowed={key: Edit({"pieces": 2}, {"pieces": 4})})
    assert refused.value.messages == ["Fountain: somebody else changed it meanwhile. It is 3 now."]
    assert borrowed(office, booking) == [FOUNTAIN | {"pieces": 3, "cost": 500}]


@pytest.mark.parametrize(
    ("first", "said"),
    [
        ({"rent": Decimal("1950.50")}, "Rent: ₹1,950.50 now."),
        ({"rent": Decimal("950.00")}, "Rent: ₹950 now."),
        ({"cost": None}, "Cost to us: empty now."),
        ({"lender": "Sample Group"}, "Whose it is: Sample Group now."),
        ({"pieces": 3, "rent": Decimal("950.00")}, "It is 3 now. Rent: ₹950 now."),
    ],
)
def test_book_16_it_says_what_the_box_that_changed_holds_now(office, booking, key, first, said):
    def edit(boxes):
        return {key: Edit({box: FOUNTAIN[box] for box in boxes}, boxes)}

    office.change(booking, borrowed=edit(first))

    typed = {"pieces": 9, "rent": Decimal(1000), "cost": Decimal(1), "lender": "Other Group"}
    both = {box: typed[box] for box in first}
    with pytest.raises(ChangedMeanwhile) as refused:
        # Nobody else touched the name, so it is not in the words.
        office.change(booking, borrowed=edit(both | {"name": "Big fountain"}))

    assert refused.value.messages == [f"Fountain: somebody else changed it meanwhile. {said}"]
    assert [one.pk for one in refused.value.there] == [key]
    assert borrowed(office, booking) == [FOUNTAIN | first]
