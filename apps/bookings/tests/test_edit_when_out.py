"""Edit on a booking that is Out, Back or Billed (docs/rules/bookings.md, BOOK-15; docs/rules/
godown.md, GODOWN-11): the same form, shorter, and the office's one door to a second trip.

It is read and sent back as in test_estimate_form.py. It is Saturday 12 December 2026, 10 in the
morning.
"""

import re
import uuid
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.selectors import borrowed_of, look_at_items, mark_of_what_left
from apps.bookings.services import Edit, LeftMeanwhile, PiecesShort
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.bookings.tests.test_booking_pages import BORROWED
from apps.bookings.tests.test_estimate_form import IN_A_PAGE, Form, swapped
from apps.users.models import Role
from apps.users.roles import PERMISSIONS

pytestmark = pytest.mark.django_db

SAVED = "Saved. What changed is kept under Changes."


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def edit(client, signed_in):
    signed_in()

    def open_form(booking):
        return Form(client, reverse("bookings:edit", args=[booking.pk]))

    return open_form


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.00"))


@pytest.fixture
def fountain():
    return uuid.uuid7()


@pytest.fixture
def out(office, dish, fountain):
    """A booking that left this morning, with 4 dishes and a borrowed fountain, back on the 14th."""
    return office.out(
        {dish: 4},
        at(12, 8),
        at(14, 11),
        borrowed={fountain: BORROWED},
        site_manager="Ravi",
        note="Two gates",
    )


def leaves(booking, now=NOW):
    """Everything of it that waits leaves now."""
    return move_to(booking, Status.OUT, now)


def counts(office, booking):
    """The pieces of each item, and how many of them are out."""
    lines = [one.line for one in office.look(booking).lines]
    return {line.item.name: (line.pieces, line.pieces_out) for line in lines}


def typed_boxes(form):
    """The boxes that a person can type in, without the key of a line."""
    names = re.findall(r'<(?:input|textarea)(?![^>]*type="hidden")[^>]*name="([^"]*)"', form.html)
    return {re.sub(r"-[0-9a-f-]{36}-", " ", name) for name in names}


# ---------------------------------------------------------------------------
# What it holds, and who opens it


def test_role_22_one_that_is_out_is_changed_by_who_changes_bookings(client, edit, out, monkeypatch):
    form = edit(out)
    monkeypatch.setitem(PERMISSIONS, "bookings.edit_booking", {Role.OWNER})

    assert form.send().status_code == 403
    assert client.get(form.address).url == reverse("bookings:booking", args=[out.pk])


@pytest.mark.parametrize(
    ("status", "boxes", "says"),
    [
        (
            Status.OUT,
            {
                "event",
                "back_at",
                "site_manager",
                "service_staff",
                "contact_name",
                "contact_phone",
                "note",
                "for_godown",
                "item_q",
                "line pieces",
                "borrowed cost",
            },
            "It is Out, so its customer, days, venue, loading and setup stay as they are.",
        ),
        (
            Status.BACK,
            {
                "event",
                "site_manager",
                "service_staff",
                "contact_name",
                "contact_phone",
                "note",
                "for_godown",
                "borrowed cost",
            },
            "It is Back, so its customer, days, venue, times and pieces stay as they are.",
        ),
        (
            Status.BILLED,
            {"borrowed cost"},
            "Its final bill is made, so only what a borrowed item costs us can change.",
        ),
    ],
)
def test_book_15_the_form_has_only_the_boxes_that_can_change(
    edit, office, out, status, boxes, says
):
    if status != Status.OUT:
        move_to(out, status, NOW)

    form = edit(out)

    assert typed_boxes(form) == boxes
    assert says in form.said
    # What cannot change is plain text, and no button asks for it.
    assert office.customer.name in form.said
    assert "change_customer" not in form.html
    assert ("<dt>What is it</dt><dd>Wedding</dd>" in form.html) == (status == Status.BILLED)
    assert str(office.venue) in form.said
    assert "Mon 14 Dec 2026" in form.said
    assert "Loading Sat 12 Dec, 8:00 AM" in form.said
    assert ("Back, expected Mon 14 Dec, 11:00 AM" in form.said) == (status != Status.OUT)
    assert "Fountain From Another group 2 pieces, ₹2,500 a piece" in form.said


@pytest.mark.parametrize("status", [Status.BOOKED, Status.OUT, Status.BACK])
def test_book_19_the_form_says_which_sheet_still_prints_what_is_for_the_godown(
    edit, office, dish, status
):
    booking = move_to(office.booked({dish: 1}, for_godown="Bring the long table"), status, NOW)
    in_time = "It is printed on the Loading Sheet"
    too_late = "The load has left. Only the sheet of a second trip still prints this."

    said = edit(booking).said

    assert (in_time in said, too_late in said) == (status == Status.BOOKED, status != Status.BOOKED)


@pytest.mark.parametrize("status", [Status.OUT, Status.BACK, Status.BILLED])
def test_book_16_sent_back_untouched_it_changes_nothing(edit, out, status):
    if status != Status.OUT:
        move_to(out, status, NOW)

    assert edit(out).save().notices == ["Nothing changed, so nothing was saved."]


@pytest.mark.parametrize("status", [Status.OUT, Status.BACK])
def test_book_15_the_details_change_once_it_left(edit, office, out, fountain, status):
    if status != Status.OUT:
        move_to(out, status, NOW)
    typed = {
        "event": "Nikah",
        "site_manager": "Suresh",
        "service_staff": "12",
        "contact_name": "Meera",
        "contact_phone": "9000000003",
        "note": "One gate",
    }

    form = edit(out).type(**typed, **{f"borrowed-{fountain}-cost": "1200"}).save()

    assert form.notices == [SAVED]
    saved = office.saved(out)
    assert {name: str(getattr(saved, name)) for name in typed} == typed | {
        "contact_phone": "+919000000003"
    }
    (one,) = borrowed_of(*office.place, out)
    assert (one.cost, one.pieces, one.rent) == (1200, BORROWED["pieces"], BORROWED["rent"])


def test_book_15_once_it_is_billed_only_the_cost_of_what_was_borrowed(edit, office, out, fountain):
    move_to(out, Status.BILLED, NOW)

    form = edit(out).type(event="Nikah", **{f"borrowed-{fountain}-cost": "1200"}).save()

    assert form.notices == [SAVED]
    assert borrowed_of(*office.place, out)[0].cost == 1200
    # Its box is not there, so what an old page sends in it says nothing.
    assert office.saved(out).event == "Wedding"


# ---------------------------------------------------------------------------
# A second trip


def test_godown_11_what_is_added_once_it_is_out_waits_for_a_second_trip(edit, office, out, dish):
    tray = office.item(20, name="Tray", rent=Decimal("40.00"))

    form = edit(out)
    assert "What you add now waits for a second trip." in form.said
    assert "Dish 4 Out, 6 available for a second trip, ₹720" in form.said
    form.type(**{f"line-{dish.pk}-pieces": "6"}).add(tray, 5).press("look")
    assert "Tray 20 available, ₹200" in form.said
    form.save()

    assert form.notices == [
        SAVED,
        "7 pieces wait for a second trip. The godown marks them Out when they leave.",
    ]
    assert counts(office, out) == {"Dish": (6, 4), "Tray": (5, 0)}
    # Until it leaves it can be lowered or taken off, and then nothing of it waits.
    form = edit(out).type(**{f"line-{tray.pk}-pieces": "0"}).press("look")
    assert "0 pieces: it is taken off." in form.said
    form.type(**{f"line-{dish.pk}-pieces": "5"}).save()
    assert form.notices[-1].startswith("1 piece waits for a second trip.")
    assert counts(office, out) == {"Dish": (5, 4)}
    leaves(out)
    assert counts(office, out) == {"Dish": (5, 5)}


@pytest.mark.parametrize("typed", ["3", "0", ""])
def test_godown_11_a_count_goes_no_lower_than_what_left(edit, office, out, dish, typed):
    form = edit(out).type(**{f"line-{dish.pk}-pieces": typed}, note="One gate").press("look")
    # They are on the truck, so it is never said to be taken off.
    assert "taken off" not in form.said
    assert "4 Out" in form.said

    form.save()

    assert form.answer.status_code == 422
    assert form.errors == ["4 left the godown already, so it cannot be less."]
    assert (counts(office, out), office.saved(out).note) == ({"Dish": (4, 4)}, "Two gates")


def test_godown_11_an_item_that_left_is_found_as_one_that_is_on_it(edit, out, dish):
    form = edit(out).type(item_q="dish", **{f"line-{dish.pk}-pieces": ""}).press("look")

    assert "Dish is on it already." in form.said
    assert form.read(form.send(f"item:{dish.pk}")).pieces(dish) == ""


def test_book_15_a_borrowed_item_for_a_second_trip_changes_until_it_leaves(edit, office, out):
    form = edit(out).press("new_borrowed")
    # The one that left has no cost that is missing, and it is not the empty one.
    (key,) = form.borrowed
    form.type(
        **{
            f"borrowed-{key}-name": "Arch",
            f"borrowed-{key}-lender": "Sample Group",
            f"borrowed-{key}-pieces": "2",
            f"borrowed-{key}-rent": "700",
        }
    ).save()
    assert form.notices[-1].startswith("2 pieces wait for a second trip.")

    form = edit(out)
    assert form.borrowed == [key]
    form.type(**{f"borrowed-{key}-name": "Gate", f"borrowed-{key}-pieces": "1"}).save()
    gate = next(one for one in borrowed_of(*office.place, out) if one.name == "Gate")
    assert (gate.pieces, gate.pieces_out) == (1, 0)

    leaves(out)
    assert edit(out).borrowed == []


def test_borrow_1_a_second_borrowed_item_comes_while_the_cost_of_the_first_is_not_known(
    edit, office, dish
):
    key = uuid.uuid7()
    borrowed = {key: BORROWED | {"cost": None}}
    booking = office.out({dish: 4}, at(12, 8), at(14, 11), borrowed=borrowed)

    form = edit(booking).press("new_borrowed")

    assert len(form.borrowed) == 1


def test_borrow_5_what_is_short_for_a_second_trip_is_borrowed_with_one_tap(edit, office, out, dish):
    office.trip({dish: 5}, at(13, 9), at(14, 9))
    form = edit(out).type(**{f"line-{dish.pk}-pieces": "7"}).press("look")
    assert "4 Out, 1 available for a second trip" in form.said
    assert "2 short. Only 1 is free for this trip." in form.said

    form.press(f"borrow:{dish.pk}")
    (key,) = form.borrowed
    form.type(**{f"borrowed-{key}-lender": "Sample Group"}).save()

    assert form.answer.status_code == 302
    assert counts(office, out) == {"Dish": (5, 4)}
    assert [one.pieces for one in borrowed_of(*office.place, out) if not one.pieces_out] == [2]


# ---------------------------------------------------------------------------
# What the form says is free is what the save counts


@pytest.mark.parametrize(
    "others",
    [
        # Nobody else, so every other piece is in the godown.
        [],
        # Booked inside the rest of the trip.
        [(3, at(13, 9), at(13, 18), Status.BOOKED)],
        # After now, and before the loading time that this load did not wait for.
        [(5, at(12, 12), at(12, 13), Status.BOOKED)],
        # Over before now, or after it: neither is in the way.
        [(6, at(11, 9), at(12, 9), Status.BACK), (6, at(14, 11), at(15, 9), Status.BOOKED)],
        # Out until later today, and one that is late.
        [(2, at(11, 9), at(12, 18), Status.OUT), (3, at(8, 9), at(10, 9), Status.OUT)],
        # Due back earlier today, and not counted yet.
        [(6, at(11, 9), at(12, 9), Status.OUT)],
    ],
)
@pytest.mark.parametrize("left", [1, 4])
def test_avail_12_a_second_trip_is_counted_by_the_form_as_by_the_save(
    edit, office, dish, others, left
):
    for pieces, start, end, status in others:
        other = office.trip({dish: pieces}, start, end, now=min(start, NOW))
        if status != Status.BOOKED:
            move_to(other, Status.OUT, start)
        if status == Status.BACK:
            move_to(other, Status.BACK, NOW)
    # It left hours before its loading time (AVAIL-5).
    booking = office.trip({dish: left}, at(12, 16), at(14, 11))
    leaves(booking, at(12, 9))

    said = edit(booking).said
    free = int(re.search(rf"{left} Out, (\d+) available for a second trip", said).group(1))

    form = edit(booking).type(**{f"line-{dish.pk}-pieces": str(left + free + 1)}).press("look")
    assert "1 short." in form.said
    with pytest.raises(PiecesShort) as refused:
        office.change(booking, pieces={dish.pk: Edit(left, left + free + 1)})
    assert [one.look.short for one in refused.value.short] == [1]
    # As many as it says are there.
    if free:
        form = edit(booking).type(**{f"line-{dish.pk}-pieces": str(left + free)}).press("look")
        assert "short" not in form.said
        assert form.save().answer.status_code == 302
    assert office.short(booking) == {}


def test_avail_12_when_every_piece_is_out_on_this_booking_none_is_free(edit, office, dish):
    booking = office.out({dish: 10}, at(12, 8), at(14, 11))

    form = edit(booking)
    assert "10 Out, 0 available for a second trip" in form.said
    assert "short" not in form.said
    form.type(**{f"line-{dish.pk}-pieces": "11"}).press("look")
    assert "1 short. None are free for this trip. You own 10." in form.said
    form.save()

    assert form.answer.status_code == 422
    assert "Dish: 1 short. You own 10." in form.said
    assert counts(office, booking) == {"Dish": (10, 10)}


def test_godown_11_the_pieces_that_wait_already_are_among_those_for_a_second_trip(
    edit, office, out, dish
):
    office.trip({dish: 3}, at(13, 9), at(14, 9))
    office.change(out, pieces={dish.pk: Edit(4, 7)})

    form = edit(out)
    assert "4 Out, 3 available for a second trip" in form.said
    form.type(**{f"line-{dish.pk}-pieces": "8"}).press("look")
    assert "1 short. Only 3 are free for this trip." in form.said


def test_avail_12_the_search_never_offers_what_left_since_the_page_was_opened(
    edit, office, out, dish
):
    """Somebody else added trays meanwhile, and they are out on this booking already."""
    tray = office.item(10, name="Tray", rent=Decimal("40.00"))
    form = edit(out)
    office.change(out, pieces={tray.pk: Edit(0, 6)})
    leaves(out)

    form.type(item_q="tray").press("look")
    assert "Tray 4 available" in form.said
    form.add(tray, 2).press("look")
    assert "Tray 6 Out, 4 available for a second trip" in form.said
    form.save()
    assert form.errors == ["6 left the godown already, so it cannot be less."]
    # Nor is it saved by guess: they typed it for a line that was not there.
    form.type(**{f"line-{tray.pk}-pieces": "8"}).save()

    assert form.answer.status_code == 422
    assert "Tray: somebody else changed it meanwhile. It is 6 now." in form.said
    assert counts(office, out) == {"Dish": (4, 4), "Tray": (6, 6)}


def test_avail_17_the_form_of_one_that_is_out_and_its_page_count_in_the_same_way(office, dish):
    booking = office.trip({dish: 4}, at(12, 16), at(14, 11))
    leaves(booking, at(12, 9))
    office.change(booking, pieces={dish.pk: Edit(4, 6)})
    office.trip({dish: 4}, at(12, 12), at(12, 13))
    booking = office.saved(booking)

    typed = look_at_items(
        *office.place,
        {dish: 6},
        loading_at=booking.loading_at,
        back_at=booking.back_at,
        now=NOW,
        booking=booking,
        already_out={dish.pk: 4},
    )

    (line,) = office.look(booking).lines
    assert typed == {dish.pk: line.look}
    assert (line.look.free, line.look.short) == (2, 0)


# ---------------------------------------------------------------------------
# A new time back


def test_avail_15_a_later_time_back_is_never_refused_and_names_who_it_leaves_short(
    edit, office, dish
):
    booking = office.out({dish: 8}, at(12, 8), at(14, 11))
    other = office.trip({dish: 5}, at(14, 14), at(16, 11))

    form = edit(booking).type(back_at="2026-12-15T11:00").save()

    assert form.notices == [
        SAVED,
        f"Short now: {other.customer.name}, booking {other.number} (3 pieces).",
    ]
    assert office.saved(booking).back_at == at(15, 11)
    # One that was just as short before is not named again.
    assert edit(booking).type(back_at="2026-12-15T12:00").save().notices == [SAVED]


def test_avail_14_more_pieces_of_a_load_that_is_late_need_a_new_time_back_first(edit, office, dish):
    booking = office.out({dish: 4}, at(9, 8), at(11, 11))
    form = edit(booking).type(**{f"line-{dish.pk}-pieces": "6"}).save()

    assert form.errors == ["This time has passed. Type the new time back."]
    form.type(back_at="2026-12-13T11:00").save()

    assert form.answer.status_code == 302
    assert counts(office, booking) == {"Dish": (6, 4)}
    # Everything else can be changed while it is late.
    late = office.out({dish: 1}, at(9, 8), at(11, 11))
    assert edit(late).type(note="They called").save().notices == [SAVED]


def test_book_5_a_time_back_before_the_event_is_refused_beside_its_box(edit, office, dish):
    booking = office.trip({dish: 1}, at(12, 8), at(20, 11), now=at(12, 7))
    leaves(booking)

    form = edit(booking).type(back_at="2026-12-19T09:00").save()

    assert form.errors == ["The time back must be on the last day of the event, or after it."]


# ---------------------------------------------------------------------------
# A load that leaves, or is counted, while the form is open


def test_book_16_one_that_leaves_while_its_form_is_open_loses_nothing_that_can_be_kept(
    edit, office, dish
):
    tray = office.item(20, name="Tray")
    hall = VenueFactory(business=office.business, name="Lake Hall")
    booking = office.booked({dish: 4, tray: 5})
    form = edit(booking).type(venue_q="lake").press("look").press(f"venue:{hall.pk}")
    form.type(note="One gate", first_day="2026-12-22").press("look")
    form.type(**{f"line-{dish.pk}-pieces": "6"}).add(office.item(5, name="Vase"), 2)
    leaves(booking)

    form.save()

    assert form.answer.status_code == 422
    assert "It is Out now, so this cannot be changed." in form.said
    # Its time back moved with an event that stays on its day, so it is as it was.
    assert (
        "Not kept, because it cannot change any more: Event date; Venue; Setup; Loading; "
        "Last day of the event." in form.said
    )
    assert "Somebody else" not in form.said
    assert form.boxes["back_at"] == "2026-12-21T11:00"
    assert (form.boxes["note"], form.pieces(dish), form.pieces(tray)) == ("One gate", "6", "5")
    assert "Dish 4 Out" in form.said
    assert "Vase" in form.said
    assert office.saved(booking).note == ""
    # They have seen it now, so what is left is meant.
    form.save()
    assert form.notices[0] == SAVED
    assert office.saved(booking).note == "One gate"
    assert counts(office, booking) == {"Dish": (6, 4), "Tray": (5, 5), "Vase": (2, 0)}


def test_book_16_a_time_back_typed_by_hand_stays_when_the_event_can_move_no_more(
    edit, office, dish
):
    booking = office.booked({dish: 4})
    form = edit(booking).type(first_day="2026-12-22").press("look")
    form.type(back_at="2026-12-23T18:00").press("look")
    leaves(booking)

    form.save()

    assert "Event date" in form.said[form.said.index("Not kept") :]
    assert form.boxes["back_at"] == "2026-12-23T18:00"


def test_book_16_a_hidden_day_that_is_no_day_breaks_nothing(edit, office, dish):
    """No page of ours sends this."""
    booking = office.booked({dish: 4})
    form = edit(booking).type(first_day="2026-12-22").press("look")
    form.type(**{"initial-first_day": "x"})
    leaves(booking)

    form.save()

    assert form.answer.status_code == 422
    assert "Event date" in form.said[form.said.index("Not kept") :]


def test_book_16_details_typed_before_it_left_are_simply_saved(edit, office, dish):
    booking = office.booked({dish: 4})
    form = edit(booking).type(note="One gate")
    leaves(booking)

    assert form.save().notices == [SAVED]
    assert office.saved(booking).note == "One gate"


def test_book_16_pieces_typed_before_it_left_are_looked_at_again(edit, office, dish):
    """Two more were meant for the truck, and it left without them."""
    booking = office.booked({dish: 4})
    form = edit(booking).type(**{f"line-{dish.pk}-pieces": "6"})
    leaves(booking)

    form.save()

    said = "What has left the godown changed meanwhile. Look at the pieces, then save again."
    assert said in form.said
    assert "What you add now waits for a second trip." in form.said
    assert counts(office, booking) == {"Dish": (4, 4)}
    form.save()
    assert counts(office, booking) == {"Dish": (6, 4)}


def test_book_16_fewer_pieces_typed_before_it_left_come_back_with_what_left(edit, office, dish):
    booking = office.booked({dish: 4})
    form = edit(booking).type(**{f"line-{dish.pk}-pieces": "3"})
    leaves(booking)

    form.save()

    assert "Dish: 4 left the godown already, so it cannot be less." in form.said
    assert form.pieces(dish) == "3"
    assert "It is Out, so its customer" in form.said


def test_book_16_a_second_trip_that_leaves_while_the_form_is_open(edit, office, out, dish):
    key = uuid.uuid7()
    arch = BORROWED | {"name": "Arch"}
    office.change(out, pieces={dish.pk: Edit(4, 6)}, borrowed={key: Edit({}, arch)})
    form = edit(out)
    form.type(**{f"line-{dish.pk}-pieces": "8", f"borrowed-{key}-rent": "900"})
    leaves(out)

    form.save()

    assert form.answer.status_code == 422
    assert "Not kept, because it cannot change any more: Arch." in form.said
    assert (form.pieces(dish), form.borrowed) == ("8", [])
    form.save()
    assert counts(office, out) == {"Dish": (8, 6)}
    assert {one.rent for one in borrowed_of(*office.place, out)} == {BORROWED["rent"]}


def test_book_16_one_that_is_counted_while_the_form_is_open(edit, office, out, dish, fountain):
    tray = office.item(20, name="Tray")
    form = edit(out).press("new_borrowed")
    (key,) = form.borrowed
    form.add(tray, 2).type(
        note="One gate",
        back_at="2026-12-15T11:00",
        **{
            f"line-{dish.pk}-pieces": "6",
            f"borrowed-{key}-name": "Arch",
            f"borrowed-{fountain}-cost": "1200",
        },
    )
    form.type(**{f"borrowed-{key}-lender": "Sample Group", f"borrowed-{key}-rent": "700"})
    move_to(out, Status.BACK, NOW)

    form.save()

    assert form.answer.status_code == 422
    assert "It is Back now, so this cannot be changed." in form.said
    for name in ("Back, expected", "Dish", "Tray", "Arch"):
        assert name in form.said[form.said.index("Not kept") :][:120]
    assert typed_boxes(form) >= {"note", "borrowed cost"}
    assert not typed_boxes(form) & {"back_at", "line pieces", "borrowed name"}
    form.save()
    assert form.notices == [SAVED]
    assert office.saved(out).note == "One gate"
    assert borrowed_of(*office.place, out)[0].cost == 1200
    assert office.saved(out).back_at == at(14, 11)


def test_book_16_a_load_that_was_undone_while_the_form_is_open_gets_every_box_back(
    edit, office, dish
):
    booking = office.booked({dish: 4})
    leaves(booking)
    form = edit(booking).type(
        note="One gate", back_at="2026-12-21T18:00", **{f"line-{dish.pk}-pieces": "6"}
    )
    move_to(booking, Status.BOOKED, NOW)

    form.save()

    assert "What has left the godown changed meanwhile." in form.said
    assert "Somebody else" not in form.said
    assert form.boxes["customer"] == str(office.customer.pk)
    assert form.boxes["venue_q"] == str(office.venue)
    # The event can move again, and what was typed by hand stays.
    form.type(first_day="2026-12-21").press("look")
    assert form.boxes["loading_at"] == "2026-12-20T14:00"
    form.save()
    assert form.notices == [SAVED]
    saved = office.saved(booking)
    assert (saved.first_day, saved.back_at, saved.note) == (on(21), at(22, 18), "One gate")
    assert counts(office, booking) == {"Dish": (6, 0)}


def test_book_15_one_that_is_billed_while_the_form_is_open_says_so(edit, office, dish):
    booking = office.out({dish: 4}, at(12, 8), at(14, 11))
    form = edit(booking).type(note="One gate")
    move_to(booking, Status.BILLED, NOW)

    form.save()

    assert form.notices == ["Not saved: it is Billed now. This is how it is."]
    assert form.answer.url == reverse("bookings:booking", args=[booking.pk])


def test_book_14_more_pieces_sent_twice_are_added_once(edit, office, out, dish):
    first = edit(out).type(**{f"line-{dish.pk}-pieces": "6"})
    second = edit(out).type(**{f"line-{dish.pk}-pieces": "6"})
    first.save()
    # Also when they left between the two sends.
    leaves(out)

    assert second.save().notices[-1] == "Nothing changed, so nothing was saved."
    assert counts(office, out) == {"Dish": (6, 6)}


def test_book_16_a_save_with_the_mark_of_another_load_changes_no_pieces(office, dish):
    booking = office.booked({dish: 4})
    before = mark_of_what_left([])
    leaves(booking)

    with pytest.raises(LeftMeanwhile):
        office.change(
            booking, left_mark=before, pieces={dish.pk: Edit(4, 6)}, changes={"note": "One gate"}
        )

    assert (counts(office, booking), office.saved(booking).note) == ({"Dish": (4, 4)}, "")
    # What is not about the pieces does not ask what left.
    assert office.change(booking, left_mark=before, changes={"note": "One gate"})[1]


# ---------------------------------------------------------------------------
# What htmx gets


@pytest.mark.parametrize("status", [Status.OUT, Status.BACK, Status.BILLED])
def test_an_ask_fills_only_places_that_the_shorter_form_has(edit, office, out, status):
    if status != Status.OUT:
        move_to(out, status, NOW)
    form = edit(out)

    answer = form.send("look", headers=IN_A_PAGE)

    assert answer.status_code == 200
    places = set(re.findall(r'id="([^"]*)"', form.html))
    assert swapped(answer.text) <= places
    # Whatever an ask waits for is on the page too.
    assert set(re.findall(r"from:#([\w-]+)", form.html)) <= places
    assert 'type="text"' not in answer.text


def test_the_form_of_one_that_is_out_makes_as_many_queries_for_many_items_as_for_few(
    client, signed_in, office
):
    signed_in()

    def queries_of(count):
        items = {office.item(5, name=f"Plate {count} {n}"): 1 for n in range(count)}
        borrowed = {uuid.uuid7(): BORROWED for _ in range(count)}
        booking = office.out(items, at(12, 8), at(14, 11), borrowed=borrowed)
        address = reverse("bookings:edit", args=[booking.pk])
        client.get(address)
        with CaptureQueriesContext(connection) as made:
            assert client.get(address).status_code == 200
        return len(made)

    assert queries_of(8) == queries_of(2)
