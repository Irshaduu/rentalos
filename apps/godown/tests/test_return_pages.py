"""The pages of the return check, and of what is missing, broken or borrowed (docs/SCREENS.md;
docs/rules/godown.md and roles.md).

The rules are tested at the services and selectors. Here: the pages, with htmx and without, and what
each role gets on them. It is Saturday 12 December 2026, 10 in the morning. The load of these tests
left on Friday, and is due back on Monday.
"""

import re
import uuid
from decimal import Decimal
from html import unescape

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at
from apps.bookings.tests.factories import move_to
from apps.core.tests.page_reader import boxes_of, without_made_up_names
from apps.godown.models import GivenBack, GoneStep, ReturnCheck
from apps.godown.selectors import price_of_borrowed
from apps.users.models import Role

IN_A_BOX = {"HX-Request": "true"}
FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
}
LEFT, DUE_BACK = at(11, 14), at(14, 11)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def dish(yard):
    return yard.item(20, name="Dish", purchase_price=Decimal("3200.00"))


@pytest.fixture
def out(yard, dish):
    """8 dishes, 1 lamp and 3 fountains are out."""
    lamp = yard.item(4, name="Lamp", purchase_price=None)
    booking = yard.trip(
        {dish: 8, lamp: 1}, LEFT, DUE_BACK, now=at(11, 9), borrowed={uuid.uuid7(): FOUNTAIN}
    )
    yard.leaves(booking, now=LEFT)
    return booking


def words(html):
    """The page's words as a person reads them, with no tags."""
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def main_of(client, address):
    html = client.get(address).text
    return html[html.index("<main") : html.index("</main>")]


def card_of(client, booking, title):
    """The words of one card of the booking's page, or nothing."""
    html = main_of(client, page_of(booking))
    cards = re.findall(
        rf'<section class="card" aria-labelledby="{title}">.*?</section>', html, re.S
    )
    return words(cards[0]) if cards else ""


def page_of(booking):
    return reverse("bookings:booking", args=[booking.pk])


def count_page_of(booking):
    return reverse("godown:return_check", args=[booking.pk])


def notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def names_of(yard, booking):
    """How the boxes of each part are named: {"Dish": "<key>-8-<the key of the first Out>"}."""
    first = next(out for out in yard.outs(booking) if not out.undone_at)
    return {
        getattr(part, "item", part).name: f"{part.pk}-{part.pieces_out}-{first.pk}"
        for part in yard.rows(booking)
    }


def typed(yard, booking, **differs):
    """What a person sends: all back, but for these, by name: (back, broken)."""
    sent = {}
    for name, box in names_of(yard, booking).items():
        way = "differs" if name in differs else "all"
        back, broken = differs.get(name, ("", ""))
        sent |= {f"way-{box}": way, f"back-{box}": back, f"broken-{box}": broken}
    return sent


def open_count(client, booking):
    """The page of a new count, as it opened: where it is sent to, and its hidden boxes."""
    html = client.get(count_page_of(booking)).text
    address = re.search(r'id="return-check"[^>]*action="([^"]+)"', html)[1]
    return address, boxes_of(html, "return-check")


def send(client, booking, boxes, headers=IN_A_BOX):
    address, opened = open_count(client, booking)
    return client.post(address, opened | boxes, headers=headers)


# ---------------------------------------------------------------------------
# Who may do what


def doors_on(client, booking):
    """Every address of the godown that the booking's page leads to, but for a load's own."""
    pattern = r"/(return-check|came-back|give-back|price)/"
    return set(re.findall(pattern, main_of(client, page_of(booking))))


GODOWN_DOORS = {"return-check", "came-back", "give-back"}


@pytest.mark.parametrize(
    ("role", "when_out", "when_back"),
    [
        (Role.OWNER, {"return-check"}, GODOWN_DOORS | {"price"}),
        (Role.GODOWN_MANAGER, {"return-check"}, GODOWN_DOORS),
        (Role.ACCOUNTANT, set(), {"price"}),
        (Role.OFFICE_STAFF, set(), set()),
    ],
)
def test_role_8_and_role_28_to_30_and_48_a_booking_shows_each_role_only_its_own_doors(
    client, signed_in, yard, out, role, when_out, when_back
):
    signed_in(role)

    assert doors_on(client, out) == when_out
    yard.counted(out, {"Dish": (6, 0), "Fountain": (2, 0)})
    assert doors_on(client, out) == when_back
    move_to(yard.saved(out), Status.BILLED, NOW)
    # Only what is on no bill is still open (BOOK-15).
    assert doors_on(client, out) == when_back & {"give-back"}


def test_role_18_the_godown_manager_gets_no_word_about_money(client, signed_in, yard, out):
    signed_in()
    seen = [main_of(client, count_page_of(out))]
    yard.counted(out, {"Dish": (6, 1), "Fountain": (2, 0)})
    row = yard.missing_row(out, "Dish")
    came_back = reverse("godown:came_back", args=[row.pk, uuid.uuid7()])
    seen.append(client.get(came_back, headers=IN_A_BOX).text)
    fountain = yard.borrowed(out, "Fountain")
    give_back = reverse("godown:give_back", args=[fountain.pk, uuid.uuid7()])
    seen.append(client.get(give_back, headers=IN_A_BOX).text)
    seen.append(main_of(client, page_of(out)))
    seen.append(main_of(client, reverse("godown:godown")))

    for html in seen:
        assert not re.search(r"₹|&#8377;|\b(rent|money|amount|cost|price|paid)\b", html, re.I)
        figures = words(without_made_up_names(html))
        assert not re.search(r"\b(3,?200|6,?400|2,?500)\b", figures)


def test_role_18_the_office_sees_what_each_one_costs(client, signed_in, yard, out):
    signed_in(Role.OFFICE_STAFF)
    yard.counted(out, {"Dish": (6, 1), "Lamp": (0, 0), "Fountain": (2, 0)})

    assert card_of(client, out, "gone-title") == (
        "Missing and broken "
        "No price yet: Lamp, Fountain. "
        "The bill can be sent once the Owner or the Accountant has typed what one costs. "
        "2 Dish Did not come back. ₹6,400 Missing "
        "1 Dish Came back broken. ₹3,200 Broken "
        "1 Lamp Did not come back. No price yet Missing "
        "1 Fountain Did not come back. From Another event group. No price yet Missing"
    )


# ---------------------------------------------------------------------------
# The return check


def test_godown_12_the_page_has_every_line_and_nothing_is_filled_in(client, signed_in, out):
    signed_in()

    html = main_of(client, count_page_of(out))

    said = words(html)
    assert f"Return check {out.customer.name}, booking {out.number}" in said
    assert "Dish 8 sent All 8 back Not all, or broken" in said
    assert "Lamp 1 sent It is back Missing, or broken" in said
    # Borrowed ones last, with whose they are (BORROW-3).
    assert "Borrowed items Fountain Fountain From Another event group 3 sent All 3 back" in said
    assert "checked" not in html
    boxes = boxes_of(html, "return-check")
    assert {value for name, value in boxes.items() if name.startswith(("back", "broken"))} == {""}


def test_godown_15_the_usual_count_is_one_tap_a_line(client, signed_in, yard, out):
    user = signed_in()

    answer = send(client, out, typed(yard, out))

    assert (answer.status_code, answer["HX-Redirect"]) == (204, page_of(out))
    # The device may forget the counts now (static/js/draft.js).
    assert "Draft-Saved" in answer
    assert notices(answer) == ["Counted. Everything came back."]
    assert yard.last_check(out).made_by == user
    assert yard.saved(out).status == Status.BACK
    assert card_of(client, out, "gone-title") == ""
    said = words(main_of(client, page_of(out)))
    assert "Borrowed items to give back 3 Fountain To Another event group Given back" in said


def test_godown_15_and_avail_17_it_says_what_is_gone_and_who_is_short_now(
    client, signed_in, yard, dish, out
):
    signed_in()
    other = yard.booked({dish: 20})

    answer = send(client, out, typed(yard, out, Dish=("6", "1"), Lamp=("0", "0")))

    assert notices(answer) == [
        "Counted: 3 missing, 1 broken.",
        f"Short now: {other.customer.name}, booking {other.number} (3 pieces).",
    ]


@pytest.mark.parametrize(
    ("dishes", "said"),
    [
        (("", "0"), "Type how many pieces."),
        (("6", ""), "Type how many pieces."),
        (("9", "0"), "Only 8 went out."),
        (("6", "7"), "Only 6 came back."),
        (("6.5", "0"), "Type the pieces as a whole number, like 48, with no commas."),
    ],
)
def test_godown_13_a_wrong_number_is_said_beside_its_line(
    client, signed_in, yard, out, dishes, said
):
    signed_in()
    boxes = typed(yard, out, Dish=dishes)

    refused = send(client, out, boxes)

    assert refused.status_code == 422
    assert words(refused.text).count(said) == 1
    # Only the form comes back, with all that was typed.
    assert "<main" not in refused.text
    kept = boxes_of(refused.text, "return-check")
    assert {name: kept[name] for name in boxes} == boxes
    assert yard.saved(out).status == Status.OUT


def test_godown_13_a_line_that_nobody_counted_is_named(client, signed_in, yard, out):
    signed_in()
    boxes = typed(yard, out)
    del boxes[f"way-{names_of(yard, out)['Lamp']}"]

    refused = send(client, out, boxes, headers={})

    assert refused.status_code == 422
    assert words(refused.text).count("Count this line.") == 1
    assert "<main" in refused.text
    assert yard.last_check(out) is None


def test_what_the_page_hides_is_never_refused(client, signed_in, yard, out):
    signed_in()
    dish = names_of(yard, out)["Dish"]

    # The two numbers were typed first, and then the line was all back.
    answer = send(client, out, typed(yard, out) | {f"back-{dish}": "6.5", f"broken-{dish}": "99"})

    assert notices(answer) == ["Counted. Everything came back."]


def test_godown_11_a_second_trip_that_waits_comes_first(client, signed_in, yard, dish, out):
    signed_in()
    address, opened = open_count(client, out)
    boxes = typed(yard, out)
    yard.change(out, pieces={dish.pk: Edit(8, 10)})

    refused = client.post(address, opened | boxes, headers=IN_A_BOX)

    # What was counted stays on the page.
    assert refused.status_code == 422
    assert "Some pieces still wait for a second trip." in refused.text
    assert "checked" in refused.text
    opened_again = client.get(count_page_of(out))
    assert opened_again.url == page_of(out)
    assert notices(opened_again)[0].startswith("Some pieces still wait for a second trip.")
    assert "return-check" not in doors_on(client, out)


def test_godown_14_when_the_load_changed_only_its_line_is_open_again(
    client, signed_in, yard, dish, out
):
    signed_in()
    address, opened = open_count(client, out)
    boxes = typed(yard, out, Fountain=("2", "0"))
    yard.change(out, pieces={dish.pk: Edit(8, 10)})
    yard.leaves(out)

    refused = client.post(address, opened | boxes, headers=IN_A_BOX)

    said = words(refused.text)
    assert "What went out changed meanwhile. Count the lines that are open again." in said
    assert "Dish 10 sent All 10 back Not all, or broken Count this line." in said
    assert said.count("Count this line.") == 1
    kept = boxes_of(refused.text, "return-check")
    now = names_of(yard, out)
    assert kept[f"back-{now['Fountain']}"] == "2"
    answer = client.post(address, kept | {f"way-{now['Dish']}": "all"}, headers=IN_A_BOX)
    assert notices(answer) == ["Counted: 1 missing."]


def test_godown_12_what_was_typed_for_a_load_that_never_left_counts_no_other_one(
    client, signed_in, yard, out
):
    signed_in()
    address, opened = open_count(client, out)
    boxes = typed(yard, out)
    yard.undo(out)
    yard.leaves(out)

    refused = client.post(address, opened | boxes, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "Draft-Saved" not in refused
    assert words(refused.text).count("Count this line.") == 3
    assert "checked" not in refused.text
    assert yard.last_check(out) is None


def test_godown_14_a_person_who_was_signed_out_is_never_told_that_it_was_saved(
    client, signed_in, yard, out
):
    signed_in()
    address, opened = open_count(client, out)
    client.logout()

    answer = client.post(address, opened | typed(yard, out), headers=IN_A_BOX)

    assert answer["HX-Redirect"].startswith(reverse("users:sign_in"))
    assert "Draft-Saved" not in answer
    assert yard.last_check(out) is None


def test_a_tap_that_comes_twice_is_saved_once_and_says_the_same(client, signed_in, yard, out):
    signed_in()
    address, opened = open_count(client, out)
    boxes = opened | typed(yard, out, Dish=("6", "0"))
    client.post(address, boxes, headers=IN_A_BOX)

    again = client.post(address, boxes, headers=IN_A_BOX)

    assert again["HX-Redirect"] == page_of(out)
    assert notices(again)[-1] == "Counted: 2 missing."
    assert ReturnCheck.objects.for_business(yard.business).count() == 1
    # Its page, loaded again because no answer came, leads to the booking.
    assert client.get(address).url == page_of(out)


def test_godown_17_two_people_who_count_see_each_other(client, signed_in, yard, out):
    signed_in()
    address, opened = open_count(client, out)
    yard.counted(out, {"Dish": (7, 0)})

    refused = client.post(address, opened | typed(yard, out, Dish=("6", "0")), headers=IN_A_BOX)

    who = yard.person.shown_name()
    assert refused.status_code == 422
    assert f"{who} counted it meanwhile, at 10:00 AM, so this count was not saved." in refused.text
    assert yard.gone(out) == {("Dish", "missing"): 1}
    # Saved once more, it takes the place of that one.
    boxes = boxes_of(refused.text, "return-check")
    assert boxes["after"] == str(yard.last_check(out).pk)
    client.post(address, boxes, headers=IN_A_BOX)
    assert yard.gone(out) == {("Dish", "missing"): 2}


def test_a_count_after_one_that_never_was_comes_back_and_can_then_be_saved(
    client, signed_in, yard, out
):
    signed_in(Role.GODOWN_MANAGER)

    answer = send(client, out, typed(yard, out) | {"after": "x"})

    assert answer.status_code == 422
    assert "The booking was changed meanwhile, so nothing was saved." in answer.text
    assert boxes_of(answer.text, "return-check")["after"] == ""
    send(client, out, typed(yard, out))
    assert yard.saved(out).status == Status.BACK


def test_an_old_page_with_another_count_never_says_that_it_was_saved(client, signed_in, yard, out):
    signed_in()
    address, opened = open_count(client, out)
    client.post(address, opened | typed(yard, out), headers=IN_A_BOX)

    refused = client.post(address, opened | typed(yard, out, Dish=("6", "0")), headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "counted it meanwhile" in refused.text
    assert yard.gone(out) == {}
    # And the page has a new key, or its next save would be taken for the first one.
    assert address not in refused.text


def test_godown_17_count_again_says_who_counted_and_starts_empty(client, signed_in, yard, out):
    signed_in()
    yard.counted(out, {"Dish": (6, 0)}, now=at(12, 9))
    who = yard.person.shown_name()

    html = main_of(client, count_page_of(out))
    assert f"{who} counted it on Sat 12 Dec, 9:00 AM. What you save now takes" in words(html)
    assert "checked" not in html
    answer = send(client, out, typed(yard, out))

    assert notices(answer) == ["Counted. Everything came back."]
    said = words(main_of(client, page_of(out)))
    assert "Back , now Sat 12 Dec, 9:00 AM," in said
    assert "Counted again Sat 12 Dec, 10:00 AM," in said


def test_godown_17_a_new_count_after_the_pieces_went_out_again_asks_for_a_stock_count(
    client, signed_in, yard, dish, out
):
    signed_in()
    yard.counted(out)
    yard.leaves(yard.booked({dish: 20}))

    answer = send(client, out, typed(yard, out, Dish=("6", "1"), Lamp=("0", "0")))

    assert notices(answer) == [
        "Counted: 3 missing, 1 broken.",
        "More pieces are out, missing or broken than the stock has: Dish (3 more). Count them, and "
        "change the count.",
    ]
    assert yard.gone(out)["Dish", "missing"] == 2


def test_godown_17_with_a_piece_marked_as_come_back_it_cannot_be_counted_again(
    client, signed_in, yard, out
):
    signed_in()
    yard.counted(out, {"Dish": (6, 0)})
    yard.came_back(out, "Dish", whole=1)

    assert "return-check" not in doors_on(client, out)
    answer = client.get(count_page_of(out))

    assert answer.url == page_of(out)
    assert "marked as come back, so it cannot be counted again" in notices(answer)[0]


def test_a_booking_that_never_left_has_no_return_check(client, signed_in, yard, dish):
    signed_in()
    booking = yard.booked({dish: 1})

    answer = client.get(count_page_of(booking))

    assert answer.url == page_of(booking)
    assert notices(answer) == ["It is Booked now, so it cannot be counted."]


def test_avail_19_a_late_load_can_be_counted_from_the_booking_that_waits_for_it(
    client, signed_in, yard, dish
):
    late = yard.trip({dish: 15}, at(8, 9), at(10, 9), now=at(8, 8))
    yard.leaves(late, now=at(8, 9))
    waits = yard.trip({dish: 10}, at(14, 9), at(16, 9), booked=False)

    signed_in()
    assert f'href="{count_page_of(late)}"' in main_of(client, page_of(waits))
    assert "If they came back, count them now." in main_of(client, page_of(waits))
    signed_in(Role.OFFICE_STAFF)
    html = main_of(client, page_of(waits))
    assert count_page_of(late) not in html
    assert "The godown counts them when they come back." in html


# ---------------------------------------------------------------------------
# Missing and broken


def came_back_box(yard, booking, name, key=None):
    row = yard.missing_row(booking, name)
    return reverse("godown:came_back", args=[row.pk, key or uuid.uuid7()])


def test_godown_19_some_come_back_whole_and_some_broken(client, signed_in, yard, out):
    signed_in()
    yard.counted(out, {"Dish": (3, 0)})
    address = came_back_box(yard, out, "Dish")

    box = client.get(address, headers=IN_A_BOX).text
    answer = client.post(address, {"whole": "2", "broken": "1"}, headers=IN_A_BOX)

    assert "Dish 5 missing Came back whole" in words(box)
    assert answer["HX-Redirect"] == page_of(out)
    assert notices(answer) == ["Saved: 2 came back whole, and 1 broken."]
    who = GoneStep.objects.for_business(yard.business).first().made_by.shown_name()
    assert card_of(client, out, "gone-title") == (
        "Missing and broken 2 Dish Did not come back Came back , Dish 1 Dish Came back broken "
        f"Broken Came back later Dish 2 whole, 1 broken Sat 12 Dec, 10:00 AM, {who} Undo , Dish"
    )


@pytest.mark.parametrize(
    ("whole", "broken", "said"),
    [
        ("", "", "Type at least one piece."),
        ("3", "", "Only 2 missing."),
        ("1.5", "", "Type the pieces as a whole number, like 48, with no commas."),
    ],
)
def test_godown_19_a_wrong_number_is_refused_in_the_box(
    client, signed_in, yard, out, whole, broken, said
):
    signed_in()
    yard.counted(out, {"Dish": (6, 0)})

    refused = client.post(
        came_back_box(yard, out, "Dish"), {"whole": whole, "broken": broken}, headers=IN_A_BOX
    )

    assert refused.status_code == 422
    assert said in words(refused.text)
    assert yard.gone(out) == {("Dish", "missing"): 2}


def test_godown_19_a_tap_that_comes_twice_is_saved_once(client, signed_in, yard, out):
    signed_in()
    yard.counted(out, {"Dish": (4, 0)})
    address = came_back_box(yard, out, "Dish")
    for pieces, said in (
        ("1", "Saved: 1 came back whole, and can be promised again."),
        ("1", "Saved: 1 came back whole, and can be promised again."),
        ("2", "Nothing new was saved: this form was used already. Open it once more from here."),
    ):
        answer = client.post(address, {"whole": pieces, "broken": ""})
        assert notices(answer)[-1] == said

    assert yard.gone(out) == {("Dish", "missing"): 3}


def test_a_borrowed_piece_that_came_back_is_for_its_owner(client, signed_in, yard, out):
    signed_in()
    yard.counted(out, {"Fountain": (2, 0)})

    answer = client.post(came_back_box(yard, out, "Fountain"), {"whole": "1", "broken": ""})

    assert notices(answer) == ["Saved: 1 came back whole. Give it back to its owner."]


def test_godown_19_a_row_with_nothing_missing_any_more_has_no_box(client, signed_in, yard, out):
    signed_in()
    yard.counted(out, {"Dish": (6, 0)})
    address = came_back_box(yard, out, "Dish")
    yard.came_back(out, "Dish", whole=2)

    assert client.get(address).url == page_of(out)
    refused = client.post(address, {"whole": "1", "broken": ""}, headers=IN_A_BOX)
    assert "None of these is missing any more." in refused.text


def test_godown_24_undo_asks_first_and_names_who_is_short_then(client, signed_in, yard, dish, out):
    signed_in()
    yard.counted(out, {"Dish": (3, 0)})
    (step,), _now = yard.came_back(out, "Dish", whole=5)
    other = yard.booked({dish: 20})
    address = reverse("godown:undo_came_back", args=[step.pk])

    asked = words(client.get(address, headers=IN_A_BOX).text)
    answer = client.post(address, headers=IN_A_BOX)

    who = yard.person.shown_name()
    assert (
        f"{who} marked on Sat 12 Dec, 10:00 AM that Dish came back: 5 whole Undo it only" in asked
    )
    assert notices(answer) == [
        "Undone. They are missing again.",
        f"Short now: {other.customer.name}, booking {other.number} (5 pieces).",
    ]
    assert notices(client.post(address))[-1] == "It was undone already."
    assert client.get(address).url == page_of(out)


def test_godown_24_the_page_says_why_a_piece_that_went_out_again_is_not_missing(
    client, signed_in, yard, dish, out
):
    signed_in()
    yard.counted(out, {"Dish": (3, 0)})
    (step,), _now = yard.came_back(out, "Dish", whole=5)
    yard.leaves(yard.booked({dish: 20}))

    answer = client.post(reverse("godown:undo_came_back", args=[step.pk]), headers=IN_A_BOX)

    said = "Only 0 of them are in the godown now, so this cannot be undone."
    assert notices(answer) == [said]
    assert yard.gone(out) == {}


# ---------------------------------------------------------------------------
# Borrowed items


def give_back_box(yard, booking, key=None):
    fountain = yard.borrowed(booking, "Fountain")
    return reverse("godown:give_back", args=[fountain.pk, key or uuid.uuid7()])


def test_a_link_beside_a_piece_says_which_item_it_marks(client, signed_in, yard, out):
    signed_in(Role.OWNER)
    yard.counted(out, {"Dish": (6, 0), "Lamp": (0, 0), "Fountain": (2, 0)})
    yard.came_back(out, "Dish", whole=1)
    yard.give_back(out, "Fountain", 1)

    html = main_of(client, page_of(out))

    links = [words(link) for link in re.findall(r"<a [^>]*hx-target.*?</a>", html, re.S)]
    links = [link.replace(" ,", ",") for link in links]
    for said in (
        "Came back, Dish",
        "Came back, Lamp",
        "Came back, Fountain",
        "Undo, Dish",
        "Type what one costs, Fountain",
        "Given back, Fountain",
        "Undo, Fountain",
    ):
        assert links.count(said) == 1, said


def test_borrow_4_given_back_opens_with_all_that_is_left(client, signed_in, yard, out):
    signed_in()
    yard.counted(out)
    address = give_back_box(yard, out)

    box = client.get(address, headers=IN_A_BOX).text
    assert "Fountain 3 to give back Its owner Another event group" in words(box)
    assert boxes_of(box, "give-back")["pieces"] == "3"
    answer = client.post(address, {"pieces": "2"}, headers=IN_A_BOX)

    assert notices(answer) == ["Saved: 2 pieces went back to their owner."]
    said = card_of(client, out, "borrowed-title")
    assert said.startswith(
        "Borrowed items to give back 1 Fountain To Another event group Given back , Fountain "
        "Given back to their owner 2 Fountain To Another event group. Sat 12 Dec, 10:00 AM,"
    )
    # Sent again, it says the same. With another number it is an old page.
    assert notices(client.post(address, {"pieces": "2"}))[-1] == notices(answer)[0]
    assert "Nothing new was saved" in notices(client.post(address, {"pieces": "1"}))[-1]
    assert yard.owed(out) == {"Fountain": 1}


def test_borrow_4_more_than_is_left_is_refused_and_undo_asks_first(client, signed_in, yard, out):
    signed_in()
    yard.counted(out)

    refused = client.post(give_back_box(yard, out), {"pieces": "4"}, headers=IN_A_BOX)
    assert refused.status_code == 422
    assert "Only 3 left to give back." in refused.text

    given, _now = yard.give_back(out, "Fountain", 3)
    assert client.get(give_back_box(yard, out)).url == page_of(out)
    address = reverse("godown:undo_give_back", args=[given.pk])
    asked = words(client.get(address, headers=IN_A_BOX).text)
    assert "that 3 Fountain went back to Another event group." in asked
    answer = client.post(address, headers=IN_A_BOX)
    assert notices(answer) == ["Undone. Their owner still waits for them."]
    assert notices(client.post(address))[-1] == "It was undone already."
    assert client.get(address).url == page_of(out)
    assert GivenBack.objects.for_business(yard.business).count() == 1


def test_godown_23_the_accountant_types_what_one_borrowed_piece_costs(client, signed_in, yard, out):
    signed_in(Role.ACCOUNTANT)
    fountain = yard.borrowed(out, "Fountain")
    address = reverse("godown:borrowed_price", args=[fountain.pk])
    assert client.get(address).url == page_of(out)
    yard.counted(out, {"Fountain": (1, 0)})
    assert "Type what one costs" in card_of(client, out, "gone-title")

    refused = client.post(address, {"price": "9,000"}, headers=IN_A_BOX)
    answer = client.post(address, {"price": "9000"}, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert price_of_borrowed(*yard.place, fountain) == 9000
    assert notices(answer) == ["Saved. One Fountain costs ₹9,000."]
    said = card_of(client, out, "gone-title")
    assert "2 Fountain Did not come back. From Another event group. ₹18,000" in said
    assert "Change what one costs" in said
    assert boxes_of(client.get(address).text, "borrowed-price")["price"] == "9000"


# ---------------------------------------------------------------------------
# The Godown page


def test_borrow_4_the_godown_lists_what_is_gone_and_what_is_to_give_back(
    client, signed_in, yard, out
):
    signed_in()
    before = words(main_of(client, reverse("godown:godown")))
    assert "Missing and broken" not in before
    assert "Borrowed items to give back" not in before
    yard.counted(out, {"Dish": (6, 1), "Fountain": (2, 0)})

    html = main_of(client, reverse("godown:godown"))

    said = words(html)
    who = f"{out.customer.name}, booking {out.number}"
    assert f"Missing and broken Pieces Dish {who} 2 2 missing Dish {who} 1 1 broken" in said
    assert (
        "Borrowed items to give back Pieces Fountain To Another event group "
        f"{who} 2 2 to give back" in said
    )
    assert html.count(f'href="{page_of(out)}"') == 4
    yard.give_back(out, "Fountain", 2)
    assert "to give back" not in words(main_of(client, reverse("godown:godown")))
