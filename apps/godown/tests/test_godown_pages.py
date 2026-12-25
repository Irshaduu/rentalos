"""The pages of the godown (docs/SCREENS.md; docs/rules/godown.md and roles.md).

The rules are tested at the services and selectors. Here: the pages, with htmx and without, and what
each role gets on them. It is Saturday 12 December 2026, 10 in the morning.
"""

import re
import uuid
from decimal import Decimal
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.services import Edit, PiecesShort
from apps.bookings.tests.conftest import NOW, at
from apps.bookings.tests.factories import move_to
from apps.core.tests.page_reader import boxes_of, notices, without_made_up_names
from apps.godown.permissions import PERMISSIONS
from apps.users.models import Role

IN_A_BOX = {"HX-Request": "true"}
GODOWN_WORK = {Role.OWNER, Role.GODOWN_MANAGER}
FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Dish", rent=Decimal("180.00"))


@pytest.fixture
def booking(yard, dish):
    return yard.trip({dish: 8}, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})


def words(html):
    """The page's words as a person reads them, with no tags."""
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def main_of(client, address):
    html = client.get(address).text
    return html[html.index("<main") : html.index("</main>")]


def page_of(booking):
    return reverse("bookings:booking", args=[booking.pk])


def box_of(booking):
    return reverse("godown:mark_out", args=[booking.pk])


def undo_of(out):
    return reverse("godown:undo_out", args=[out.pk])


def send(client, booking, form_id="everything", **typed):
    """Sends one of the two forms of the box as it opened, with these boxes changed."""
    boxes = boxes_of(client.get(box_of(booking), headers=IN_A_BOX).text, form_id)
    return client.post(box_of(booking), boxes | typed, headers=IN_A_BOX)


def count_box(yard, booking, name):
    parts = {getattr(part, "item", part).name: part.pk for part in yard.load(booking).parts}
    return f"loaded-{parts[name]}"


# ---------------------------------------------------------------------------
# Who may do what


def test_role_26_to_31_and_48_each_permission_has_its_roles():
    assert PERMISSIONS == {
        "see_godown": GODOWN_WORK,
        "print_papers": GODOWN_WORK,
        "mark_out": GODOWN_WORK,
        "check_return": GODOWN_WORK,
        "mark_came_back": GODOWN_WORK,
        "give_back": GODOWN_WORK,
        "send_damage_bill": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
        "set_borrowed_price": {Role.OWNER, Role.ACCOUNTANT},
    }


def doors_on(client, booking):
    """Every address of a load that the booking's page leads to."""
    pattern = r"/(mark-out|undo|time-back)/"
    return set(re.findall(pattern, main_of(client, page_of(booking))))


@pytest.mark.parametrize(
    ("role", "booked", "out"),
    [
        (Role.OWNER, {"mark-out"}, {"undo", "time-back"}),
        (Role.GODOWN_MANAGER, {"mark-out"}, {"undo", "time-back"}),
        (Role.OFFICE_STAFF, set(), {"time-back"}),
        (Role.ACCOUNTANT, set(), set()),
    ],
)
def test_role_8_and_role_45_a_booking_shows_each_role_only_its_own_step(
    client, signed_in, yard, booking, role, booked, out
):
    signed_in(role)

    assert doors_on(client, booking) == booked
    yard.leaves(booking)
    assert doors_on(client, booking) == out
    move_to(yard.saved(booking), Status.BACK, NOW)
    assert doors_on(client, booking) == set()


def test_role_18_the_godown_manager_gets_no_word_about_money(client, signed_in, yard, booking):
    signed_in()
    seen = [main_of(client, reverse("godown:godown"))]
    seen.append(client.get(box_of(booking), headers=IN_A_BOX).text)
    out, _now = yard.leaves(booking, {"Dish": 7})
    seen.append(client.get(undo_of(out), headers=IN_A_BOX).text)
    seen.append(main_of(client, page_of(booking)))

    for html in seen:
        assert not re.search(r"₹|&#8377;|\b(rent|money|amount|cost|paid|balance)\b", html, re.I)
        assert not re.search(r"\b(180|2,?500)\b", words(without_made_up_names(html)))


# ---------------------------------------------------------------------------
# The timetable


def test_godown_1_and_2_the_timetable_says_late_first_then_each_day(
    client, signed_in, yard, dish, booking
):
    signed_in()
    late = yard.trip({dish: 2}, at(8, 9), at(10, 9), now=at(8, 8))
    yard.leaves(late, now=at(8, 9))
    yard.change(late, now=at(9), pieces={dish.pk: Edit(2, 3)})
    not_marked = yard.trip({dish: 1}, at(11, 9), at(13, 9), now=at(11, 8))

    html = main_of(client, reverse("godown:godown"))
    said = words(html)

    who, town = yard.customer.name, yard.venue.town
    assert "Godown Today: 2 loads go out, 0 come back." in said
    assert (
        f"Late Thu 10 Dec Comes back {who} Wedding, {town} 2 days late 2 pieces Not back yet "
        f"Fri 11 Dec Goes out {who} Wedding, {town} 1 day late 1 piece Not marked Out" in said
    )
    assert (
        f"Sat 12 Dec, today Waits Second trip {who} Wedding, {town} 1 piece To load "
        f"2:00 PM Goes out {who} Wedding, {town} 11 pieces To load" in said
    )
    assert f"Sun 13 Dec, tomorrow 9:00 AM Comes back {who}" in said
    assert re.findall(r'href="(/bookings/[^"]+)"', html)[:2] == [page_of(late), page_of(not_marked)]


def test_the_timetable_with_nothing_on_it(client, signed_in):
    signed_in()

    said = words(main_of(client, reverse("godown:godown")))

    # A load that left this morning is gone from today, so nothing is said about all of today.
    assert "Sat 12 Dec, today Nothing more goes out or comes back. Sun 13 Dec" in said
    assert "tomorrow Nothing goes out or comes back." in said
    assert "Late" not in said


# ---------------------------------------------------------------------------
# Mark Out


def test_godown_6_everything_loaded_is_one_tap(client, signed_in, yard, booking):
    user = signed_in()
    box = client.get(box_of(booking), headers=IN_A_BOX).text
    assert "Did all 11 pieces in 2 items load?" in words(box)
    assert "Dish Booked 8" in words(box)
    # The borrowed ones stand last (GODOWN-4).
    assert words(box).index("Dish") < words(box).index("Fountain From Another event group.")

    answer = send(client, booking)

    assert answer.status_code == 204
    assert answer["HX-Redirect"] == page_of(booking)
    assert notices(answer) == ["It is Out, with 11 pieces."]
    assert yard.last_out(booking).made_by == user


def test_godown_7_a_line_is_put_right_higher_or_lower(client, signed_in, yard, dish, booking):
    signed_in()
    other = yard.trip({dish: 12}, at(13, 14), at(15, 11))
    boxes = {
        count_box(yard, booking, "Dish"): "10",
        count_box(yard, booking, "Fountain"): "0",
    }

    answer = send(client, booking, "counts", **boxes)

    assert notices(answer) == [
        "It is Out, with 10 pieces.",
        f"Short now: {other.customer.name}, booking {other.number} (2 pieces).",
    ]
    assert yard.parts(booking) == {"Dish": (10, 10), "Fountain": (0, 0)}


def test_godown_7_and_avail_15_one_that_was_as_short_before_is_not_named(
    client, signed_in, yard, dish
):
    signed_in()
    late = yard.trip({dish: 15}, at(8, 9), at(10, 9), now=at(8, 8))
    yard.leaves(late, now=at(8, 9))
    load = yard.trip({dish: 2}, at(12, 14), at(17, 9), now=at(9, 8))
    short = yard.trip({dish: 18}, at(16, 9), at(18, 9), now=at(9, 8))
    assert yard.short(short) == {"Dish": 15}

    # It leaves as it was booked, is expected back earlier, and is undone: each time the other one
    # is as short as before.
    assert notices(send(client, load)) == ["It is Out, with 2 pieces."]
    time_back = reverse("bookings:time_back", args=[load.pk])
    client.post(time_back, {"back_at": "2026-12-17T08:00"}, headers=IN_A_BOX)
    undone = notices(client.post(undo_of(yard.last_out(load)), headers=IN_A_BOX))
    assert yard.saved(load).back_at == at(17, 8)
    assert "Undone. It is Booked again." in undone
    assert not any("Short now" in said for said in undone)

    # One more than was booked is one that the other one misses.
    more = send(client, load, "counts", **{count_box(yard, load, "Dish"): "3"})
    assert notices(more)[-1] == (
        f"Short now: {short.customer.name}, booking {short.number} (16 pieces)."
    )


def test_godown_8_more_than_the_stock_has_asks_for_a_count(client, signed_in, yard, booking):
    signed_in()

    answer = send(client, booking, "counts", **{count_box(yard, booking, "Dish"): "23"})

    assert notices(answer)[1] == (
        "More left than the stock says is there: Dish (3 more). Count them, and change the count."
    )
    assert yard.saved(booking).status == Status.OUT


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("", "Type how many pieces."),
        ("6.5", "Type the pieces as a whole number, like 48, with no commas."),
        ("-1", "Type the pieces as a whole number, like 48, with no commas."),
    ],
)
def test_godown_7_a_count_that_is_no_number_is_said_beside_its_line(
    client, signed_in, yard, booking, typed, said
):
    signed_in()
    name = count_box(yard, booking, "Dish")

    refused = send(client, booking, "counts", **{name: typed})

    assert refused.status_code == 422
    assert said in words(refused.text)
    assert '<details class="fold" open>' in refused.text
    assert boxes_of(refused.text, "counts")[name] == typed
    assert yard.saved(booking).status == Status.BOOKED


def test_godown_7_nothing_loaded_is_refused(client, signed_in, yard, booking):
    signed_in()
    nothing = {count_box(yard, booking, name): "0" for name in ("Dish", "Fountain")}

    refused = send(client, booking, "counts", **nothing)

    assert refused.status_code == 422
    assert "Nothing is loaded." in refused.text


def test_a_load_that_changed_meanwhile_comes_back_with_what_was_typed(
    client, signed_in, yard, dish, booking
):
    signed_in()
    name = count_box(yard, booking, "Dish")
    boxes = boxes_of(client.get(box_of(booking), headers=IN_A_BOX).text, "counts")
    tray = yard.item(9, name="Tray")
    yard.change(booking, pieces={dish.pk: Edit(8, 9), tray.pk: Edit(0, 4)})

    again = client.post(box_of(booking), boxes | {name: "6"}, headers=IN_A_BOX)

    assert again.status_code == 422
    assert "The booking was changed meanwhile, so nothing was saved." in again.text
    assert "Dish Booked 9" in words(again.text)
    sent = boxes_of(again.text, "counts")
    assert (sent[name], sent[count_box(yard, booking, "Tray")]) == ("6", "4")
    assert yard.saved(booking).status == Status.BOOKED
    assert notices(client.post(box_of(booking), sent, headers=IN_A_BOX)) == [
        "It is Out, with 13 pieces."
    ]
    assert yard.parts(booking)["Dish"] == (6, 6)


def test_book_16_a_line_that_nobody_touched_takes_what_the_office_changed(
    client, signed_in, yard, dish, booking
):
    signed_in()
    spoon = yard.item(200, name="Spoon")
    yard.change(booking, pieces={spoon.pk: Edit(0, 120)})
    typed, untouched = (count_box(yard, booking, name) for name in ("Dish", "Spoon"))
    boxes = boxes_of(client.get(box_of(booking), headers=IN_A_BOX).text, "counts")
    yard.change(booking, pieces={spoon.pk: Edit(120, 50)})

    again = client.post(box_of(booking), boxes | {typed: "9"}, headers=IN_A_BOX)

    sent = boxes_of(again.text, "counts")
    assert (sent[typed], sent[untouched]) == ("9", "50")
    # Changed once more: what was typed is still known as typed.
    yard.change(booking, pieces={spoon.pk: Edit(50, 60), dish.pk: Edit(8, 9)})
    sent = boxes_of(client.post(box_of(booking), sent, headers=IN_A_BOX).text, "counts")
    assert (sent[typed], sent[untouched]) == ("9", "60")
    client.post(box_of(booking), sent, headers=IN_A_BOX)
    assert yard.parts(booking) == {"Dish": (9, 9), "Fountain": (3, 3), "Spoon": (60, 60)}


def test_a_tap_that_comes_twice_says_that_it_was_marked_already(client, signed_in, yard, booking):
    signed_in()
    boxes = boxes_of(client.get(box_of(booking)).text, "everything")
    first = client.post(box_of(booking), boxes)

    second = client.post(box_of(booking), boxes)

    assert first.url == second.url == page_of(booking)
    assert notices(second)[-1] == "It was marked Out already."
    assert len(yard.outs(booking)) == 1


def test_a_booking_with_nothing_to_load_has_no_box(client, signed_in, yard, dish, booking):
    signed_in()
    yard.leaves(booking)
    estimate = yard.make({dish: 1})

    assert client.get(box_of(booking)).url == page_of(booking)
    assert client.get(box_of(estimate)).url == page_of(estimate)
    refused = client.post(box_of(estimate), {"everything": "yes"})
    assert refused.url == page_of(estimate)
    assert notices(refused) == ["It is Estimate now, so it cannot be marked Out."]


def test_godown_11_a_second_trip_is_a_step_of_its_own(client, signed_in, yard, dish, booking):
    signed_in()
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 10)})

    said = words(main_of(client, page_of(booking)))
    box = words(client.get(box_of(booking), headers=IN_A_BOX).text)
    answer = send(client, booking)

    waits = "2 pieces wait for a second trip. Mark them Out when they leave. 2 Dish"
    assert f"{waits} Loading Sheet Mark Out" in said
    assert "The second trip. Did all 2 pieces in 1 item load?" in box
    assert "Fountain" not in box
    assert notices(answer) == ["The second trip is Out, with 2 pieces."]


@pytest.mark.parametrize("role", [Role.OFFICE_STAFF, Role.ACCOUNTANT])
def test_godown_11_every_role_reads_that_a_second_trip_still_waits(
    client, signed_in, yard, dish, booking, role
):
    """The page says Out and shows all the pieces, as if all of them had left."""
    signed_in(role)
    yard.leaves(booking)
    assert "second trip" not in main_of(client, page_of(booking))

    yard.change(booking, pieces={dish.pk: Edit(8, 10)})

    html = main_of(client, page_of(booking))
    assert "2 pieces wait for a second trip. 2 Dish" in words(html)
    assert "Mark" not in words(html)
    assert "mark-out" not in html


def test_avail_13_a_late_booking_whose_second_trip_waits_gets_a_new_time_back(
    client, signed_in, yard, dish
):
    signed_in(Role.OWNER)
    tray = yard.item(10, name="Tray")
    late = yard.trip({dish: 2}, at(8, 9), at(10, 9), now=at(8, 8))
    yard.leaves(late, now=at(8, 9))
    yard.change(late, now=at(9), pieces={tray.pk: Edit(0, 6)})
    waits = yard.trip({tray: 8}, at(14, 9), at(15, 9), booked=False)
    with pytest.raises(PiecesShort):
        yard.book(waits)

    html = main_of(client, page_of(waits))

    assert (
        f"Waits for 4 pieces, 2 days late Held for a second trip of {yard.customer.name}, "
        f"booking {late.number}, which is not back yet: 4 Tray Ask the godown if they left too."
    ) in words(html)
    assert "Not marked Out" not in words(html)
    door = f"{reverse('bookings:time_back', args=[late.pk])}?for={waits.pk}"
    assert f'href="{door}"' in html
    client.post(door, {"back_at": "2026-12-13T09:00"}, headers=IN_A_BOX)
    assert yard.book(waits)[1]


# ---------------------------------------------------------------------------
# Undo


def test_godown_9_undo_asks_first_and_says_when_it_leaves_the_booking_short(
    client, signed_in, yard, dish
):
    signed_in()
    booking = yard.trip({dish: 15}, at(12, 14), at(14, 11))
    out, _now = yard.leaves(booking, {"Dish": 5})
    other = yard.trip({dish: 15}, at(12, 15), at(14, 11))

    asked = words(client.get(undo_of(out), headers=IN_A_BOX).text)
    answer = client.post(undo_of(out), headers=IN_A_BOX)

    who = yard.person.shown_name()
    assert f"{who} marked 5 pieces Out on Sat 12 Dec, 10:00 AM." in asked
    assert answer["HX-Redirect"] == page_of(booking)
    assert notices(answer) == [
        "Undone. It is Booked again.",
        "It is 10 pieces short now.",
        f"Short now: {other.customer.name}, booking {other.number} (10 pieces).",
    ]
    assert notices(client.post(undo_of(out)))[-1] == "It was undone already."
    assert client.get(undo_of(out)).url == page_of(booking)


def test_godown_9_one_that_is_counted_is_not_undone(client, signed_in, yard, booking):
    signed_in()
    out, _now = yard.leaves(booking)
    move_to(yard.saved(booking), Status.BACK, NOW)

    assert client.get(undo_of(out)).url == page_of(booking)
    refused = client.post(undo_of(out))

    assert notices(refused) == ["It is Back now, so this cannot be undone any more."]
    assert yard.saved(booking).status == Status.BACK


def test_godown_9_undoing_a_second_trip_says_that_it_waits_again(
    client, signed_in, yard, dish, booking
):
    signed_in()
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 10)})
    out, _now = yard.leaves(booking)

    answer = client.post(undo_of(out), headers=IN_A_BOX)

    assert notices(answer) == ["Undone. The second trip waits again."]
    assert yard.saved(booking).status == Status.OUT
