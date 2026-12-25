"""The Loading Sheet and the delivery list (docs/rules/godown.md, papers.md and bookings.md): what
stands on them, each print, and the paper that is not right any more.

It is Saturday 12 December 2026, 10 in the morning, unless a test says otherwise.
"""

import hashlib
import json
import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.http import Http404
from django.template import loader

from apps.bookings.models import Status
from apps.bookings.services import Edit, give_time_back
from apps.bookings.tests.conftest import NOW, at, on
from apps.core.tests.page_reader import without_random_digits
from apps.core.tests.paper_reader import boxes, cells, foot, pages_of, rows, words_in
from apps.customers.tests.factories import CustomerFactory
from apps.godown.models import SheetPrint
from apps.godown.selectors import delivery_list, loading_sheet, old_sheets, timetable
from apps.godown.services import print_sheet, set_borrowed_price
from apps.godown.tests.conftest import Yard
from apps.godown.tests.factories import SheetPrintFactory
from apps.stock.services import edit_item
from apps.stock.tests.factories import CategoryFactory
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

MINUTE = timedelta(minutes=1)
FOUNTAIN = {
    "name": "Fountain",
    "lender": "Another event group",
    "pieces": 3,
    "rent": Decimal("2500.00"),
    "cost": Decimal("1500.00"),
}


@pytest.fixture
def vessels(yard):
    return CategoryFactory(business=yard.business, name="Vessels", place=1)


@pytest.fixture
def cloths(yard):
    return CategoryFactory(business=yard.business, name="Cloths", place=2)


@pytest.fixture
def dish(yard, vessels):
    return yard.item(20, name="Dish", category=vessels)


@pytest.fixture
def tray(yard, vessels):
    return yard.item(50, name="Tray", category=vessels)


@pytest.fixture
def booking(yard, dish, tray):
    """Leaves at 2 in the afternoon, and is back on Monday at 11."""
    return yard.trip({dish: 8, tray: 30}, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})


def sheet_of(yard, booking):
    return loading_sheet(*yard.place, yard.saved(booking))


def prints(yard, booking, now=NOW, key=None):
    return print_sheet(*yard.place, booking.pk, key or uuid.uuid7(), yard.person, now=now)


def is_old(yard, booking):
    return booking.pk in old_sheets(*yard.place, [yard.saved(booking)])


def sheet_paper(yard, booking, *, copy=None, printed_at=NOW):
    """The sheet's pages, as its file has them."""
    sheet = sheet_of(yard, booking)
    context = {
        "booking": sheet.booking,
        "sheet": sheet,
        "copy": copy or sheet.next_copy,
        "printed_at": printed_at,
        "details": BusinessDetailsFactory.build(logo=b""),
        "file_name": "Loading Sheet",
    }
    return pages_of("godown/loading_sheet.html", context).pages


def delivery_paper(yard, booking):
    context = {
        "booking": yard.saved(booking),
        "delivery": delivery_list(*yard.place, yard.saved(booking)),
        "details": BusinessDetailsFactory.build(logo=b""),
        "file_name": "Delivery list",
    }
    return pages_of("godown/delivery_list.html", context).pages


def words(page):
    """The words of a page, line by line, with one space between them."""
    lines = [words_in(box) for box in boxes(page, "LineBox")]
    return re.sub(r"\s+", " ", " ".join(lines))


# ---------------------------------------------------------------------------
# What stands on the sheet


def test_godown_3_and_paper_11_one_paper_serves_the_whole_trip(yard, dish):
    yard.customer.name = "Pearl Events"
    yard.customer.save()
    booking = yard.booked(
        {dish: 8},
        loading_at=at(12, 14),
        setup_at=at(13, 9),
        back_at=at(14, 11),
        first_day=on(13),
        last_day=on(14),
        site_manager="Made-up Manager",
        contact_name="Sample Uncle",
        contact_phone="+919000000021",
    )

    (page,) = sheet_paper(yard, booking)
    said = words(page)

    assert f"Loading Sheet Booking {booking.number} Customer Pearl Events" in said
    for fact in (
        "Event Wedding, Sun 13 Dec to Mon 14 Dec 2026",
        f"Venue {yard.venue.name}, {yard.venue.town}",
        "Contact at the venue Sample Uncle, 90000 00021",
        "Loading Sat 12 Dec, 2:00 PM",
        "Back, expected Mon 14 Dec, 11:00 AM",
        "Setup Sun 13 Dec, 9:00 AM",
        "Site manager Made-up Manager",
        "Loaded by Received by, site manager Back, and checked by",
        "Printed on 12 Dec 2026, 10:00 AM",
    ):
        assert fact in said, fact
    # Lines to write on, for what nobody knows yet.
    assert "Vehicle number Driver" in said
    assert len([box for box in boxes(page, "BlockBox") if is_a(box, "paper__line")]) == 2
    # Two of the names take two lines each.
    assert cells(page) == [
        *("Item", "Sent", "Loaded", "Sitecheck", "Cameback", "Broken", "Notes"),
        "Vessels",
        *("Dish", "8", "", "", "", "", ""),
    ]
    assert len([box for box in boxes(page, "InlineBlockBox") if is_a(box, "paper__box")]) == 2


def test_paper_11_what_the_office_wrote_for_the_godown_stands_before_the_items(yard, dish):
    """The site manager has only this paper. The customer signs the delivery list, so it is not on
    that one, and the note of the booking is on neither."""
    long = "Bring the long table. " * 9
    booking = yard.booked({dish: 8}, for_godown=long, note="They call on Friday")

    (page,) = sheet_paper(yard, booking)
    said = words(page)

    assert f"Driver For the godown {long.strip()} Item Sent" in said
    assert "Friday" not in said
    # Over the whole width, so 197 letters take two lines.
    lines = [line for line in boxes(page, "LineBox") if "table" in words_in(line)]
    assert len(lines) == 2
    yard.leaves(booking)
    (page,) = delivery_paper(yard, booking)
    assert "long table" not in words(page)


def test_paper_11_each_line_for_the_godown_is_a_line_on_the_paper(yard, dish):
    booking = yard.booked({dish: 8}, for_godown="Ladder 1\nExtension boards 3\nNo glass jars")

    (page,) = sheet_paper(yard, booking)

    lines = [words_in(line).strip() for line in boxes(page, "LineBox")]
    first = lines.index("Ladder 1")
    assert lines[first : first + 3] == ["Ladder 1", "Extension boards 3", "No glass jars"]


def test_paper_11_with_nothing_for_the_godown_the_sheet_says_nothing(yard, booking):
    (page,) = sheet_paper(yard, booking)

    assert "For the godown" not in words(page)


def test_godown_5_a_sheet_from_before_it_had_words_for_the_godown_stays_right(yard, dish):
    """So on the day of the update nobody is asked to print a sheet again that did not change."""
    booking = yard.saved(yard.booked({dish: 8}, contact_name="Meera", site_manager="Ravi"))
    times = (booking.loading_at, booking.setup_at, booking.back_at)
    # What the version before kept of a sheet.
    venue = booking.venue
    held = [booking.customer.name, "Wedding", venue.name, venue.town, "Meera", "", "Ravi"]
    held += ["2026-12-20", "2026-12-20", *(at.timestamp() for at in times)]
    held += [[(dish.category.name, dish.name, 8)], []]
    before = hashlib.sha256(json.dumps(held).encode()).hexdigest()

    def mark_with(words):
        yard.change(booking, changes={"for_godown": words})
        return loading_sheet(*yard.place, yard.saved(booking)).mark

    assert loading_sheet(*yard.place, booking).mark == before
    assert mark_with("Bring the long table") != before
    assert mark_with("") == before


def is_a(box, name):
    return box.element is not None and name in (box.element.get("class") or "").split()


def test_paper_2_a_date_never_breaks_in_two(yard, booking):
    """Also beside other words in a narrow column, like the event's name."""
    papers = [*sheet_paper(yard, booking)]
    yard.leaves(booking)
    papers += delivery_paper(yard, booking)

    assert len(papers) == 2
    for page in papers:
        lines = [words_in(box) for box in boxes(page, "LineBox")]
        assert [line for line in lines if "Mon 14 Dec 2026" in line], lines


def test_paper_11_what_is_not_known_yet_is_a_line_to_write_on(yard, booking):
    """The site manager's name, the contact, the vehicle and the driver."""
    (page,) = sheet_paper(yard, booking)

    lines = [box for box in boxes(page, "BlockBox") if is_a(box, "paper__line")]
    assert len(lines) == 4
    # Room for a hand: 7 mm high, and the cells of the table 11.
    assert min(box.border_height() for box in lines) * 25.4 / 96 >= 6.9
    written = [box for box in boxes(page, "TableCellBox") if is_a(box, "paper__count")][2:]
    assert min(box.border_height() for box in written) * 25.4 / 96 >= 10.9


def test_godown_4_and_borrow_3_categories_in_their_order_then_names_and_borrowed_last(
    yard, vessels, cloths
):
    items = {
        yard.item(50, name=name, category=category): 1
        for name, category in (
            ("White cloth", cloths),
            ("apron", cloths),
            ("Tray", vessels),
            ("bowl", vessels),
        )
    }
    booking = yard.trip(items, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})
    sheet = sheet_of(yard, booking)
    said = [cell for cell in cells(sheet_paper(yard, booking)[0]) if cell][7:]

    assert said == [
        *("Vessels", "bowl", "1", "Tray", "1", "Cloths", "apron", "1", "White cloth", "1"),
        *("Borrowed items, to give back", "Fountain, from Another event group", "3"),
    ]
    # Mark Out is in the same order, so the two are read side by side.
    assert [part.pk for part in sheet.load.parts] == [part.pk for part in yard.load(booking).parts]


@pytest.mark.parametrize("lines", [1, 7, 8, 9, 10, 45])
def test_paper_4_a_long_sheet_breaks_well_and_keeps_its_places_to_sign(yard, vessels, lines):
    items = {yard.item(50, name=f"Item {n:02}", category=vessels): 4 for n in range(lines)}
    booking = yard.trip(items, at(12, 14), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})

    pages = sheet_paper(yard, booking)

    assert sum(rows(page).count("line") for page in pages) == lines + 1
    for number, page in enumerate(pages, start=1):
        # The names of the columns on every page, and never only the places to sign.
        assert rows(page)[0] == "head"
        assert rows(page)[-1] == "line"
        assert foot(page) == [f"Loading Sheet Booking {booking.number}", f"{number} / {len(pages)}"]
    assert "Back, and checked by" in words(pages[-1])
    assert "Printed on" in words(pages[-1])


# ---------------------------------------------------------------------------
# No money


#: Stands in every amount of the booking, and nowhere else.
MARKED = Decimal("7177.71")


def test_paper_11_and_12_no_amount_of_the_booking_is_on_either_paper(yard, vessels, monkeypatch):
    """Also not where only the file's own text shows it, like a title or a comment."""
    dish = yard.item(20, name="Dish", category=vessels, rent=MARKED, purchase_price=MARKED)
    borrowed = {uuid.uuid7(): FOUNTAIN | {"rent": MARKED, "cost": MARKED}}
    booking = yard.trip(
        {dish: 8}, at(12, 14), at(14, 11), borrowed=borrowed, note="They pay 7177.71 in cash"
    )
    seen, real = [], loader.render_to_string

    def keep(*args, **kwargs):
        seen.append(real(*args, **kwargs))
        return seen[-1]

    monkeypatch.setattr("apps.core.pdf.render_to_string", keep)

    papers = [words(page) for page in sheet_paper(yard, booking)]
    yard.leaves(booking)
    papers += [words(page) for page in delivery_paper(yard, booking)]
    # Opened again after the count, when what is missing has its price too (GODOWN-16, GODOWN-23).
    yard.counted(booking, {"Dish": (6, 0), "Fountain": (0, 0)})
    fountain = yard.borrowed(booking, "Fountain")
    set_borrowed_price(*yard.place, fountain.pk, yard.person, price=MARKED)
    papers += [words(page) for page in delivery_paper(yard, booking)]

    # The rows are there, so the search has read the papers.
    assert len(seen) == len(papers) == 3
    for text in [*seen, *papers]:
        assert "Dish" in text
        assert "Fountain" in text
        amount = r"7,?177|\u20b9|&#8377;|\b(rent|cost|amount|price|pay)\b"
        assert not re.search(amount, without_random_digits(text), re.I)


# ---------------------------------------------------------------------------
# Each print


def test_godown_5_each_print_is_kept_with_who_and_when(yard, booking):
    first = prints(yard, booking)
    again = prints(yard, booking, now=NOW + MINUTE)

    kept = SheetPrint.objects.for_business(yard.business).order_by("made_at")
    assert [(one.pk, one.made_by, one.made_at) for one in kept] == [
        (first.pk, yard.person, NOW),
        (again.pk, yard.person, NOW + MINUTE),
    ]
    # Nothing changed between them, so they are one paper, printed twice.
    assert [one.copy for one in kept] == [1, 1]
    with pytest.raises(TypeError):
        first.save()


def test_godown_5_the_sheet_says_when_it_was_printed_and_which_copy_it_is(yard, booking):
    first = sheet_paper(yard, booking, printed_at=at(12, 9, 5))[0]
    second = sheet_paper(yard, booking, copy=2)[0]

    assert "Printed on 12 Dec 2026, 9:05 AM" in words(first)
    assert "Copy" not in words(first)
    # At its top, and at the foot of every page.
    assert f"Booking {booking.number}, Copy 2" in words(second)
    assert foot(second)[0] == f"Loading Sheet Booking {booking.number}, Copy 2"


@pytest.mark.parametrize(
    "changes",
    [
        {"event": "Nikah"},
        {"loading_at": at(12, 13)},
        {"setup_at": at(12, 20)},
        {"back_at": at(14, 12)},
        {"site_manager": "Made-up Manager"},
        {"contact_name": "Sample Uncle"},
        {"contact_phone": "+919000000021"},
        {"for_godown": "Bring the long table"},
    ],
    ids=lambda changes: next(iter(changes)),
)
def test_godown_5_a_change_of_what_the_sheet_says_asks_for_copy_2(yard, booking, changes):
    assert not is_old(yard, booking)
    prints(yard, booking)
    assert not is_old(yard, booking)

    yard.change(booking, changes=changes)

    assert is_old(yard, booking)
    second = prints(yard, booking)
    assert second.copy == 2
    assert not is_old(yard, booking)


def test_godown_5_another_first_or_last_day_alone_asks_for_a_new_print(yard, booking):
    """The three times are sent as they are, or they would move with the day (BOOK-4)."""
    booking = yard.saved(booking)
    times = {name: getattr(booking, name) for name in ("loading_at", "setup_at", "back_at")}
    prints(yard, booking)

    for days in ((on(13), on(14)), (on(13), on(13))):
        yard.change(booking, changes={"first_day": days[0], "last_day": days[1], **times})
        now = yard.saved(booking)
        assert (now.first_day, now.last_day) == days
        assert {name: getattr(now, name) for name in times} == times
        assert is_old(yard, booking)
        prints(yard, booking)


def rename(record, **now):
    """A new name, as its own page saves it."""
    for name, value in now.items():
        setattr(record, name, value)
    record.save()


@pytest.mark.parametrize("what", ["customer", "venue", "town", "another customer", "category"])
def test_godown_5_a_new_name_of_anything_on_the_sheet_asks_for_copy_2(
    yard, tray, cloths, booking, what
):
    prints(yard, booking)

    match what:
        case "customer":
            rename(yard.customer, name="Pearl Events and Sons")
        case "venue":
            rename(yard.venue, name="Another Hall")
        case "town":
            rename(yard.venue, town="Another Town")
        case "another customer":
            other = CustomerFactory(business=yard.business, name="Other Events")
            yard.change(booking, changes={"customer": other})
        case "category":
            # The last row stands under another heading then, and every row keeps its place.
            edit_item(yard.business, tray.pk, yard.person, changes={"category": cloths})

    assert is_old(yard, booking)
    assert prints(yard, booking).copy == 2


@pytest.mark.parametrize("change", [{"name": "Big fountain"}, {"lender": "Another lender"}])
def test_godown_5_a_new_name_or_lender_of_a_borrowed_item_asks_for_copy_2(yard, booking, change):
    prints(yard, booking)
    (fountain,) = yard.load(booking).borrowed

    yard.change(booking, borrowed={fountain.pk: Edit(FOUNTAIN, FOUNTAIN | change)})

    assert is_old(yard, booking)


def test_godown_5_a_change_of_its_pieces_asks_for_a_new_print_each_time(yard, dish, tray, booking):
    prints(yard, booking)
    cloth = yard.item(40, name="Cloth")
    (fountain,) = yard.load(booking).borrowed

    for copy, pieces in enumerate(
        ({dish.pk: Edit(8, 9)}, {tray.pk: Edit(30, 0)}, {cloth.pk: Edit(0, 12)}), start=2
    ):
        yard.change(booking, pieces=pieces)
        assert is_old(yard, booking)
        assert prints(yard, booking).copy == copy
    fewer = Edit(FOUNTAIN, FOUNTAIN | {"pieces": 2})
    yard.change(booking, borrowed={fountain.pk: fewer})
    assert prints(yard, booking).copy == 5
    # Back to an earlier count: the paper in the godown is the last one, and it is wrong again.
    yard.change(booking, borrowed={fountain.pk: Edit(fewer.now, FOUNTAIN)})
    assert is_old(yard, booking)
    assert prints(yard, booking).copy == 6


def test_godown_5_what_is_not_on_the_sheet_asks_for_nothing(yard, dish, booking):
    prints(yard, booking)

    yard.change(booking, changes={"note": "They call on Friday", "service_staff": 6})
    edit_item(yard.business, dish.pk, yard.person, changes={"rent": Decimal("250.00")})
    # The top of every paper: the load under it is the same.
    BusinessDetailsFactory(business=yard.business, phone="+919000000031")

    assert not is_old(yard, booking)


def test_godown_5_a_new_name_of_an_item_is_on_the_sheet_too(yard, dish, booking):
    prints(yard, booking)

    edit_item(yard.business, dish.pk, yard.person, changes={"name": "Dish, big"})

    assert is_old(yard, booking)


def test_godown_5_one_booking_never_takes_the_prints_of_another(yard, dish, booking):
    other = yard.trip({dish: 2}, at(12, 15), at(14, 11))
    prints(yard, booking)
    yard.change(other, pieces={dish.pk: Edit(2, 3)})

    assert not is_old(yard, other)
    assert prints(yard, other).copy == 1
    assert set(old_sheets(*yard.place, [yard.saved(booking), yard.saved(other)])) == set()


def test_godown_5_it_is_asked_only_until_the_booking_is_out(yard, dish, booking):
    prints(yard, booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})
    assert is_old(yard, booking)

    out, _now = yard.leaves(booking)

    assert not is_old(yard, booking)
    assert sheet_of(yard, booking) is None
    assert prints(yard, booking) is None
    # It never left, so the load waits again, and so does its new print.
    yard.undo(booking, out=out)
    assert is_old(yard, booking)


def test_godown_9_a_sheet_is_right_again_after_an_undo(yard, booking):
    prints(yard, booking)
    yard.leaves(booking, {"Dish": 5})

    yard.undo(booking)

    assert not is_old(yard, booking)
    assert sheet_of(yard, booking).next_copy == 1


def test_godown_5_the_timetable_names_each_load_whose_sheet_is_old(yard, dish, booking):
    right = yard.trip({dish: 2}, at(12, 15), at(14, 11))
    never_printed = yard.trip({dish: 2}, at(12, 16), at(14, 11))
    for one in (booking, right):
        prints(yard, one)
    for one in (booking, never_printed):
        yard.change(one, changes={"event": "Nikah"})

    today = timetable(*yard.place, NOW).today

    assert {move.booking: move.sheet_is_old for move in today.moves} == {
        booking: True,
        right: False,
        never_printed: False,
    }


def test_godown_11_a_second_trip_has_a_sheet_of_only_its_own_pieces(yard, dish, tray, booking):
    prints(yard, booking)
    yard.change(booking, changes={"event": "Nikah"})
    prints(yard, booking)
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 10)})

    # The paper that left is the right one, and the new one was never printed.
    assert not is_old(yard, booking)
    (page,) = sheet_paper(yard, booking)
    assert foot(page)[0] == f"Loading Sheet Booking {booking.number}, second trip"
    assert cells(page)[7:10] == ["Vessels", "Dish", "2"]
    # It has no loading time, and the first one's has passed: a line to write on (PAPER-11).
    said = words(page)
    assert "Loading Setup" in said
    assert "2:00 PM" not in said
    assert "Tray" not in words(page)
    assert "Fountain" not in words(page)

    # It is counted on its own.
    assert prints(yard, booking).copy == 1
    yard.change(booking, pieces={tray.pk: Edit(30, 31)})
    assert is_old(yard, booking)
    second = prints(yard, booking)
    assert (second.trip, second.copy) == (2, 2)
    # A new time back is on it too.
    give_time_back(*yard.place, booking.pk, yard.person, back_at=at(15, 11), now=NOW)
    assert is_old(yard, booking)

    yard.leaves(booking)
    yard.change(booking, pieces={tray.pk: Edit(31, 32)})
    assert foot(sheet_paper(yard, booking)[0])[0].endswith("trip 3")


def test_godown_5_nothing_to_load_has_no_sheet(yard, dish, booking):
    estimate = yard.make({dish: 1})
    yard.cancel(booking)

    for one in (estimate, booking):
        assert sheet_of(yard, one) is None
        assert prints(yard, one) is None
    assert not SheetPrint.objects.for_business(yard.business).exists()


def test_the_same_tap_sent_twice_keeps_one_print(yard, booking):
    key = uuid.uuid7()

    first = prints(yard, booking, key=key)
    second = prints(yard, booking, NOW + MINUTE / 2, key=key)

    assert first == second
    assert second.made_at == NOW
    assert SheetPrint.objects.for_business(yard.business).count() == 1


def test_godown_5_a_page_left_open_never_prints_an_older_sheet(yard, dish, booking):
    key = uuid.uuid7()
    prints(yard, booking, key=key)
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})

    new = prints(yard, booking, NOW + MINUTE, key=key)

    assert (new.pk != key, new.copy, new.made_at) == (True, 2, NOW + MINUTE)
    assert not is_old(yard, booking)


def test_godown_5_a_sheet_that_changed_and_changed_back_takes_a_new_copy(yard, dish, booking):
    """From one page that stays open. The highest copy is the right one, so Copy 1 never comes back
    after a wrong Copy 2, although it holds the same as the sheet does now."""
    key = uuid.uuid7()
    first = prints(yard, booking, key=key)
    yard.change(booking, pieces={dish.pk: Edit(8, 9)})
    second = prints(yard, booking, NOW + MINUTE / 4, key=key)
    yard.change(booking, pieces={dish.pk: Edit(9, 8)})

    third = prints(yard, booking, NOW + MINUTE / 2, key=key)

    assert [first.copy, second.copy, third.copy] == [1, 2, 3]
    assert third.mark == first.mark
    assert not is_old(yard, booking)
    sheet = sheet_of(yard, booking)
    assert [sheet.is_print_of_now(one) for one in (first, second, third)] == [False, False, True]


@pytest.mark.parametrize("after", [MINUTE, timedelta(hours=3)])
def test_godown_5_a_later_tap_on_an_open_page_is_a_print_of_its_own(yard, booking, after):
    key, later = uuid.uuid7(), NOW + after
    first = prints(yard, booking, key=key)

    second = prints(yard, booking, later, key=key)
    # A double tap on that same page makes one print too.
    again = prints(yard, booking, later + MINUTE - timedelta(seconds=1), key=key)

    assert first != second == again
    assert (second.copy, second.made_at) == (1, later)
    assert SheetPrint.objects.for_business(yard.business).count() == 2


def test_godown_5_a_tap_never_takes_the_print_of_another_person(yard, booking):
    key = uuid.uuid7()
    prints(yard, booking, key=key)
    other = MembershipFactory(branch=yard.branch).user
    theirs = print_sheet(*yard.place, booking.pk, uuid.uuid7(), other, now=NOW + MINUTE / 4)

    mine = prints(yard, booking, NOW + MINUTE / 2, key=key)

    assert mine != theirs
    assert (mine.made_by, mine.made_at) == (yard.person, NOW + MINUTE / 2)


def test_a_print_belongs_to_its_booking_and_its_branch(yard, dish, booking):
    key = uuid.uuid7()
    prints(yard, booking, key=key)
    other = yard.trip({dish: 1}, at(12, 15), at(14, 11))

    with pytest.raises(Http404):
        prints(yard, other, key=key)
    with pytest.raises(Http404):
        prints(Yard(), booking)
    for wrong in ({"trip": 0}, {"copy": 0}):
        with pytest.raises(IntegrityError), transaction.atomic():
            SheetPrintFactory(branch=yard.branch, booking=booking, **wrong)


def test_the_sheets_of_a_list_take_the_same_queries_however_many(
    yard, dish, booking, django_assert_num_queries
):
    def look(bookings):
        # The lines, the borrowed items, the loads that left, and the prints.
        with django_assert_num_queries(4):
            old_sheets(*yard.place, bookings)

    bookings = [yard.saved(booking)]
    prints(yard, booking)
    look(bookings)
    for hour in range(15, 20):
        one = yard.trip({dish: 1}, at(12, hour), at(14, 11), borrowed={uuid.uuid7(): FOUNTAIN})
        prints(yard, one)
        bookings.append(yard.saved(one))
    look(bookings)


# ---------------------------------------------------------------------------
# The delivery list


def test_paper_12_the_delivery_list_holds_what_was_really_sent(yard, dish, booking):
    assert delivery_list(*yard.place, yard.saved(booking)) is None
    yard.leaves(booking, {"Dish": 7, "Tray": 0}, now=at(11, 18))

    (page,) = delivery_paper(yard, booking)

    # The day it left, which here is one before its loading time.
    assert foot(page)[0] == f"Delivery list Booking {booking.number}, 11 Dec 2026"
    assert cells(page) == [
        *("Item", "Pieces", "Vessels", "Dish", "7"),
        *("Other items", "Fountain", "3"),
        *("Pieces in all", "10"),
    ]
    said = words(page)
    assert "Given by Received by Date" in said
    # The customer reads it: whose the fountain is stays with us.
    assert "Another event group" not in said


def test_paper_12_a_second_trip_joins_the_list_once_it_left(yard, dish, booking):
    yard.leaves(booking)
    yard.change(booking, pieces={dish.pk: Edit(8, 10)})
    assert cells(delivery_paper(yard, booking)[0])[3:5] == ["Dish", "8"]

    out, _now = yard.leaves(booking, now=at(13, 9))

    shown = delivery_list(*yard.place, yard.saved(booking))
    assert (shown.pieces, shown.left_at) == (43, at(13, 9))
    yard.undo(booking, out=out)
    assert delivery_list(*yard.place, yard.saved(booking)).pieces == 41
    yard.undo(booking)
    assert yard.saved(booking).status == Status.BOOKED
    assert delivery_list(*yard.place, yard.saved(booking)) is None


def test_paper_4_a_long_delivery_list_keeps_its_total_and_its_places_to_sign(yard, vessels):
    items = {yard.item(50, name=f"Item {n:02}", category=vessels): 4 for n in range(45)}
    booking = yard.trip(items, at(12, 14), at(14, 11))
    yard.leaves(booking)

    pages = delivery_paper(yard, booking)

    assert len(pages) > 1
    assert {rows(page)[0] for page in pages} == {"head"}
    assert rows(pages[-1])[-2:] == ["line", "total"]
    assert "Received by" in words(pages[-1])
