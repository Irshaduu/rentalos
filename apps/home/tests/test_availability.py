"""The page Availability (docs/rules/availability.md; docs/rules/roles.md, ROLE-43). How many
pieces are available is tested in stock and bookings. Here: what the page shows of it, and how a
day, a month and a search are asked for. It is Saturday 12 December 2026, 10 in the morning."""

import re
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bookings.tests.conftest import NOW, at
from apps.core.sources import Sources
from apps.home.permissions import PERMISSIONS
from apps.stock import holds
from apps.stock.holds import Hold, HoldKind
from apps.stock.models import Category, Why
from apps.stock.services import change_count, make_categories
from apps.stock.tests.factories import ItemFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

PAGE = "/availability/"
AN_ASK = {"HX-Request": "true"}

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture(autouse=True)
def signed_in(client, office):
    member = MembershipFactory(branch=office.branch, role=Role.OFFICE_STAFF)
    client.force_login(member.user)


@pytest.fixture
def categories(office):
    make_categories(office.business)
    return {one.name: one for one in Category.objects.for_business(office.business)}


@pytest.fixture
def dish(office, categories):
    return office.item(160, name="Chafing dish, steel", category=categories["Serving Vessels"])


@pytest.fixture
def counter(office, categories):
    return office.item(10, name="Buffet counter", category=categories["Counters"])


def words(html):
    """The page's words as a person reads them, with no tags."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def row_of(html, item):
    """The words of one item's row."""
    return words(re.search(rf'<li id="item-{item.pk}">(.*?)</li>', html, re.S).group(1))


def day_of(html, day):
    """The start tag of a day on the calendar, and its words."""
    found = re.search(rf"<(?:a|span)[^>]*calendar__day[^>]*><span>{day}<.*?</(?:a|span)>", html)
    tag = found.group().split("><span>")[0]
    return tag, words(html[found.start() :].split("</span></span>")[0])


def address_in(tag):
    return unescape(re.search(r'href="([^"]*)"', tag).group(1))


def test_role_43_the_owner_the_office_and_the_godown_see_what_is_available():
    assert PERMISSIONS["see_availability"] == {
        Role.OWNER,
        Role.OFFICE_STAFF,
        Role.GODOWN_MANAGER,
    }


def test_avail_9_a_row_says_where_the_pieces_are_on_the_day(client, office, dish):
    office.out({dish: 40}, at(11, 9), at(21, 11))
    office.booked({dish: 30}, day=20)

    today = row_of(client.get(PAGE).text, dish)
    that_day = row_of(client.get(PAGE, {"day": "2026-12-20"}).text, dish)

    assert today == "Chafing dish, steel 160 owned 40 out 120 available"
    assert that_day == "Chafing dish, steel 160 owned 30 booked 40 out 90 available"


def test_avail_8_a_day_shows_its_busiest_moment(client, office, dish):
    # One is back at 11:00, and the other leaves at 11:00: they share the pieces. The
    # one that leaves takes more, so the day does not begin with its busiest moment.
    office.trip({dish: 90}, at(18, 9), at(20, 11))
    office.trip({dish: 100}, at(20, 11), at(21, 11))

    html = client.get(PAGE, {"day": "2026-12-20"}).text

    assert row_of(html, dish) == "Chafing dish, steel 160 owned 100 booked 60 available"


@pytest.mark.parametrize(
    ("pieces", "said", "tone"),
    [
        (128, "32 available", None),
        (129, "31 few left", "is-low"),
        (160, "0 none left", "is-none"),
    ],
)
def test_avail_10_only_few_left_and_none_left_have_a_colour_and_their_words(
    client, office, dish, pieces, said, tone
):
    office.booked({dish: pieces}, day=20)

    html = client.get(PAGE, {"day": "2026-12-20"}).text

    assert row_of(html, dish).endswith(said)
    assert set(re.findall(r"is-(?:low|none)", html)) == ({tone} if tone else set())


def test_avail_17_a_day_that_is_short_says_so_in_red_with_each_item(client, office, dish, counter):
    office.booked({dish: 150, counter: 10}, day=20)
    change_count(
        *office.place,
        office.venue.pk,
        office.person,
        item=dish,
        pieces=22,
        why=Why.LOST,
        note="",
        warned=True,
    )

    # Whatever is searched.
    html = client.get(PAGE, {"day": "2026-12-20", "q": "counter"}).text
    said = words(html)

    assert (
        "Bookings hold more than you own on this day: 12 Chafing dish, steel "
        "Borrow pieces, or lower a booking." in said
    )
    html = client.get(PAGE, {"day": "2026-12-20"}).text
    assert row_of(html, dish) == "Chafing dish, steel 138 owned 150 booked 0 12 short"
    assert "Bookings hold more" not in client.get(PAGE, {"day": "2026-12-23"}).text


def test_missing_and_broken_pieces_show_under_the_name(client, dish, monkeypatch):
    sources = Sources()
    sources.add(
        lambda business, branch, items, now: [
            Hold(dish.pk, pieces, at(10), None, kind, dish.pk, 1001, "Pearl", "Wedding", at(10))
            for kind, pieces in ((HoldKind.MISSING, 2), (HoldKind.BROKEN, 1))
        ]
    )
    monkeypatch.setattr(holds, "hold_sources", sources)

    html = client.get(PAGE).text

    assert row_of(html, dish) == "Chafing dish, steel 2 missing, 1 broken 160 owned 157 available"


def test_a_row_opens_the_items_box_on_the_same_day(client, dish):
    html = client.get(PAGE, {"day": "2026-12-20"}).text

    assert html.count(f"/stock/{dish.pk}/?day=2026-12-20") == 2


@pytest.mark.parametrize(
    ("role", "asked", "leads_to"),
    [
        (Role.GODOWN_MANAGER, "?day=2026-12-20", "/availability/?day=2026-12-20"),
        (Role.GODOWN_MANAGER, "", "/stock/"),
        # This role has no Availability (ROLE-43).
        (Role.ACCOUNTANT, "?day=2026-12-20", "/stock/"),
    ],
)
def test_close_on_an_items_own_page_leads_back_to_the_day_it_was_opened_on(
    client, office, dish, role, asked, leads_to
):
    client.force_login(MembershipFactory(branch=office.branch, role=role).user)
    html = client.get(f"/stock/{dish.pk}/{asked}").text

    assert address_in(re.search(r"<a [^>]*data-box-close>", html).group()) == leads_to


@pytest.mark.parametrize(
    ("role", "has_it"),
    [(Role.OWNER, True), (Role.OFFICE_STAFF, True), (Role.GODOWN_MANAGER, False)],
)
def test_role_20_who_makes_estimates_starts_one_on_the_picked_day(
    client, office, dish, role, has_it
):
    client.force_login(MembershipFactory(branch=office.branch, role=role).user)
    html = client.get(PAGE, {"day": "2026-12-20"}).text

    door = re.search(r'<a [^>]*href="(/bookings/new/[^"]+)">(?=<svg.*Estimate for this day)', html)
    assert bool(door) == has_it
    assert ("Estimate for this day" in html) == has_it
    if door:
        # The form opens with that day in its box.
        assert 'value="2026-12-20"' in client.get(door.group(1)).text


# ---------------------------------------------------------------------------
# The day and the calendar


def test_avail_11_a_past_day_is_plain_and_a_later_one_is_picked_with_a_tap(client, office, dish):
    office.booked({dish: 1}, day=13)
    html = client.get(PAGE).text

    past, said = day_of(html, 11)
    assert past.startswith("<span")
    assert "href" not in past
    assert said == "11 Dec, 0 events"
    today, said = day_of(html, 12)
    assert 'aria-current="date"' in today
    assert "calendar__day--ring" in today
    assert said == "12 Dec, today, 0 events"
    tomorrow, said = day_of(html, 13)
    assert said == "13 Dec, 1 event"
    assert "calendar__day--1" in tomorrow
    html = client.get(address_in(tomorrow)).text
    assert 'aria-current="date"' in day_of(html, 13)[0]
    assert "calendar__day--ring" not in day_of(html, 12)[0]
    assert ">Sun 13 Dec</h2>" in html


@pytest.mark.parametrize(
    ("asked", "shown"),
    [
        ("", "Today, Sat 12 Dec"),
        ("2026-12-11", "Today, Sat 12 Dec"),
        ("no day", "Today, Sat 12 Dec"),
        ("2026-12-13", "Sun 13 Dec"),
        ("2027-01-02", "Sat 2 Jan 2027"),
        ("2028-12-11", "Mon 11 Dec 2028"),
        ("2028-12-12", "Mon 11 Dec 2028"),
        ("9999-12-31", "Mon 11 Dec 2028"),
    ],
)
def test_avail_11_the_page_shows_the_nearest_day_that_can_be_picked(client, dish, asked, shown):
    html = client.get(PAGE, {"day": asked}).text

    assert f'<h2 class="day-heading">{shown}</h2>' in html


def test_avail_11_and_home_7_the_calendar_ends_at_the_last_day(client, dish):
    html = client.get(PAGE, {"month": "2028-12"}).text

    assert day_of(html, 11)[0].startswith("<a")
    assert day_of(html, 12)[0].startswith("<span")
    # Its day is still in front, not past.
    assert "calendar__day--past" not in html
    assert re.search(r'aria-label="Next month" disabled', html)
    assert not re.search(r'aria-label="Previous month" disabled', html)


def test_home_7_the_calendar_starts_at_this_month_and_leads_back_to_today(client, dish):
    html = client.get(PAGE).text
    assert re.search(r'aria-label="Previous month" disabled', html)
    assert "</svg>Today</a>" not in html

    onward = re.search(r'<a [^>]*aria-label="Next month"', html).group()
    html = client.get(address_in(onward)).text

    assert ">January 2027</h2>" in html
    # Another month is only looked at: the day stays.
    assert ">Today, Sat 12 Dec</h2>" in html
    back = re.search(r"<a [^>]*>(?=<svg[^>]*><use [^>]*></use></svg>Today</a>)", html).group()
    assert address_in(back) == PAGE


def test_home_7_the_calendar_counts_the_same_events_for_every_role(client, office, dish):
    # Loaded on the 19th, on the 20th, and back on the 21st: the Godown Manager's Home counts the
    # loads, and Availability the events.
    office.booked({dish: 1}, day=20)
    godown = MembershipFactory(branch=office.branch, role=Role.GODOWN_MANAGER)
    client.force_login(godown.user)

    html = client.get(PAGE).text

    assert [day_of(html, day)[1] for day in (19, 20, 21)] == [
        "19 Dec, 0 events",
        "20 Dec, 1 event",
        "21 Dec, 0 events",
    ]


# ---------------------------------------------------------------------------
# The search


def test_a_day_a_month_and_a_chip_keep_the_search_and_the_search_keeps_them(
    client, categories, dish, counter
):
    vessels = str(categories["Serving Vessels"].pk)
    asked = {"day": "2026-12-20", "month": "2027-01", "q": "dish", "category": vessels}
    html = client.get(PAGE, asked).text

    everything = f"q=dish&category={vessels}"
    assert address_in(day_of(html, 5)[0]) == f"{PAGE}?day=2027-01-05&{everything}"
    onward = re.search(r'<a [^>]*aria-label="Next month"', html).group()
    assert address_in(onward) == f"{PAGE}?day=2026-12-20&month=2027-02&{everything}"
    all_of_them = re.search(r'<a class="chips__one"[^>]*>All', html).group()
    assert address_in(all_of_them) == f"{PAGE}?day=2026-12-20&month=2027-01&q=dish"
    for name, value in (("day", "2026-12-20"), ("month", "2027-01")):
        assert f'<input type="hidden" name="{name}" value="{value}" form="find">' in html
    assert f'name="category" value="{vessels}"' in html
    clear = re.search(r'<a class="search__clear"[^>]*>', html).group()
    assert address_in(clear) == f"{PAGE}?day=2026-12-20&month=2027-01&category={vessels}"


def test_the_search_as_it_is_typed_gets_only_what_changes(client, dish, counter):
    asked = {"day": "2026-12-20", "month": "2026-12", "q": " Dish "}
    answer = client.get(PAGE, asked, headers=AN_ASK)

    assert answer["HX-Replace-Url"] == f"{PAGE}?day=2026-12-20&q=Dish"
    assert "<html" not in answer.text
    assert "Chafing" in answer.text
    assert "Buffet counter" not in answer.text
    assert "<mark>dish</mark>" in answer.text
    assert "Showing 1 of 2 items." in answer.text
    for place in ("calendar", "line", "kept", "short", "chips", "found"):
        assert f'id="day-{place}" hx-swap-oob=' in answer.text
    # The days keep what was typed since the page opened.
    assert address_in(day_of(answer.text, 21)[0]) == f"{PAGE}?day=2026-12-21&q=Dish"


def test_a_page_left_open_past_midnight_moves_on_to_the_new_day_everywhere(client, dish):
    # What a page opened the day before sends when somebody types, or saves in an item's box.
    asked = {"day": "2026-12-11", "month": "2026-12", "q": "dish"}
    html = client.get(PAGE, asked, headers=AN_ASK).text

    assert ">Today, Sat 12 Dec</h2>" in html
    assert re.search(r'href="/bookings/new/[^"]+\?day=2026-12-12"', html)
    assert '<input type="hidden" name="day" value="2026-12-12" form="find">' in html
    assert "calendar__day--ring" in day_of(html, 12)[0]
    assert "2026-12-11" not in html


def test_every_place_the_answer_changes_is_on_the_page(client, dish):
    html = client.get(PAGE).text
    answer = client.get(PAGE, {"q": "dish"}, headers=AN_ASK).text

    for place in re.findall(r'id="([^"]+)" hx-swap-oob', answer):
        assert f'id="{place}"' in html


def test_a_search_that_finds_nothing_keeps_the_day_on_its_way_out(client, categories, dish):
    counters = str(categories["Counters"].pk)
    html = client.get(PAGE, {"day": "2026-12-20", "q": "dish", "category": counters}).text

    assert 'No item in Counters matches "dish". 1 item in another category does.' in words(html)
    assert f'href="{PAGE}?day=2026-12-20&amp;q=dish"' in html
    assert f'href="{PAGE}?day=2026-12-20">Clear the search' in html


def test_an_empty_stock_says_so(client):
    html = client.get(PAGE).text

    assert "No items yet" in html
    assert 'id="find"' not in html


def test_avail_7_a_cancelled_booking_frees_its_pieces_at_once(client, office, dish):
    booking = office.booked({dish: 60}, day=20)
    office.cancel(booking)

    html = client.get(PAGE, {"day": "2026-12-20"}).text

    assert row_of(html, dish) == "Chafing dish, steel 160 owned 160 available"


def test_bus_5_the_items_of_another_business_never_show(client, dish):
    ItemFactory(name="Theirs")

    assert "Theirs" not in client.get(PAGE).text


def test_stock_15_no_purchase_price_is_read(client, dish):
    with CaptureQueriesContext(connection) as queries:
        client.get(PAGE)

    assert not [one for one in queries.captured_queries if "purchase_price" in one["sql"]]
