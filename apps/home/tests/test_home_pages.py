"""The pages of Home: the start page, the box of an event and the box of a day (docs/SCREENS.md;
docs/rules/bookings.md, Home). What they read is tested in test_home.py. Here: the words, the doors,
what htmx gets, and what each role gets. It is Saturday 12 December 2026, 10 in the morning."""

import re
import uuid
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.bills.tests.conftest import Till
from apps.bookings.models import Status
from apps.bookings.services import Edit
from apps.bookings.tests.conftest import NOW, at, on
from apps.bookings.tests.factories import VenueFactory, move_to
from apps.core.tests.page_reader import main_of, without_random_digits
from apps.core.tests.page_reader import words as page_words
from apps.customers.tests.factories import CustomerFactory
from apps.godown.services import print_sheet
from apps.home.permissions import PERMISSIONS
from apps.stock.models import Category
from apps.stock.services import make_categories
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

AN_ASK = {"HX-Request": "true"}
MAP = "https://maps.app.goo.gl/sample"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def that_morning(monkeypatch):
    """Every page looks at the clock at the moment of these tests."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def signed_in(client, office):
    def sign_in(role=Role.OFFICE_STAFF):
        member = MembershipFactory(branch=office.branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in


@pytest.fixture
def dish(office):
    return office.item(10, name="Dish", rent=Decimal("180.00"))


def words(html):
    """The page's words as a person reads them, with no tags."""
    return page_words(html).replace(" ,", ",")


def seen(html):
    """The same, without what only a screen reader hears."""
    return words(re.sub(r'<span class="sr-only">[^<]*</span>', "", html))


def html_of_card(html, booking):
    return re.search(rf'<article class="event" id="event-{booking.pk}">.*?</article>', html, re.S)[
        0
    ]


def card_of(html, booking):
    """The words of one event's card."""
    return seen(html_of_card(html, booking))


def event_box(client, booking, **more):
    return client.get(reverse("home:event", args=[booking.pk]), **more)


def day_box(client, day):
    return client.get(reverse("home:day"), {"day": f"2026-12-{day:02}"}, headers=AN_ASK).text


def test_home_3_and_home_6_who_works_with_the_loads_of_a_day():
    # A role without it gets the loads.
    assert set(Role) - PERMISSIONS["see_events_by_day"] == {Role.GODOWN_MANAGER}
    assert PERMISSIONS["see_late_loads"] == {Role.OWNER, Role.GODOWN_MANAGER}


# ---------------------------------------------------------------------------
# The start page


def test_home_is_the_start_page_and_names_no_day_with_nothing(client, signed_in):
    signed_in()

    said = seen(main_of(client.get("/").text))

    assert "December 2026" in said
    assert said.endswith("No booked events from today on.")


def test_a_card_says_who_where_the_trip_and_the_load(client, signed_in, office, dish):
    signed_in()
    office.venue.map_link = MAP
    office.venue.save()
    booking = office.booked({dish: 4}, day=14, site_manager="Sample Manager")

    html = client.get("/").text

    assert "Mon 14 Dec" in seen(html)
    assert card_of(html, booking) == (
        f"{office.customer.name} Wedding In 2 days {office.venue} Map "
        "Loading Tomorrow 2:00 PM Event Mon 14 Dec Back Tue 11:00 AM "
        "4 pieces Sample Manager, site manager"
    )


def test_a_card_says_the_date_of_each_stop_when_the_event_is_a_week_away(
    client, signed_in, office, dish
):
    signed_in()
    near = office.booked({dish: 1}, day=17)
    far = office.booked({dish: 1}, day=18)

    html = client.get("/").text

    assert "Loading Wed 2:00 PM Event Thu 17 Dec Back Fri 11:00 AM 1 piece Not set, site" in (
        card_of(html, near)
    )
    assert "Loading Thu 17 Dec 2:00 PM Event Fri 18 Dec Back Sat 19 Dec 11:00 AM" in (
        card_of(html, far)
    )


def test_an_event_over_several_days_and_one_of_next_year(client, signed_in, office, dish):
    signed_in()
    booking = office.booked({dish: 1}, first_day=on(24), last_day=on(26))
    office.booked({dish: 1}, day=33)

    html = client.get("/", {"until": "2027-01-10"}).text

    assert "Event Thu 24 Dec to Sat 26 Dec" in card_of(html, booking)
    assert "Sat 2 Jan 2027" in seen(html)


def test_the_marks_of_the_trip_are_said_to_a_screen_reader_too(client, signed_in, office, dish):
    signed_in()
    office.out({dish: 1}, at(11, 14), at(12, 23))

    html = client.get("/").text

    assert "Loading, done" in words(html)
    assert "Event, now" in words(html)
    assert 'class="trip trip--out"' in html


def test_a_home_has_the_sign_of_a_house(client, signed_in, office, dish):
    signed_in()
    home = VenueFactory(business=office.business, name="Home", customer=office.customer)
    office.booked({dish: 1}, venue=home)

    place = client.get("/").text.split('class="event__place"')[1].split("</p>")[0]

    assert "#house" in place
    assert "Map" not in place


def test_avail_18_the_lines_of_a_hand_over(client, signed_in, office, dish):
    signed_in()
    pearl = CustomerFactory(business=office.business, name="Pearl Events")
    lotus = CustomerFactory(business=office.business, name="Lotus Events")
    first = office.trip({dish: 8}, at(12, 14), at(13, 11), customer=pearl)
    second = office.trip({dish: 6}, at(14, 9), at(15, 11), customer=lotus)

    html = client.get("/").text

    assert card_of(html, first).endswith("Then 4 pieces go to Lotus Events, loading Mon, 9:00 AM")
    assert card_of(html, second).endswith(
        "Waits for 4 pieces from Pearl Events, back tomorrow, 11:00 AM"
    )
    assert "hands__one--bad" not in html


def test_avail_18_pieces_that_go_to_a_second_trip_name_no_loading_time(client, signed_in, office):
    signed_in()
    pot, pan = office.item(12, name="Pot"), office.item(2, name="Pan")
    lotus = CustomerFactory(business=office.business, name="Lotus Events")
    giving = office.out({pot: 7, pan: 2}, at(10, 9), at(12, 9))
    second = office.out({pot: 1}, at(11, 14), at(14, 11), customer=lotus)
    office.change(second, pieces={pot.pk: Edit(1, 5)})
    office.lose(pot, 2)

    # The first load of it left yesterday. These pieces did not.
    assert card_of(client.get("/").text, giving).endswith(
        "Then 2 pieces go to Lotus Events, for a second trip"
    )
    assert f"Then pieces go to Lotus Events Booking {second.number}, for a second trip 2 Pot" in (
        seen(event_box(client, giving).text)
    )

    # Beside a load that has a time, that time is said.
    planned = office.trip({pan: 2}, at(12, 14), at(14, 11), booked=False)
    move_to(planned, Status.BOOKED, NOW)
    assert card_of(client.get("/").text, giving).endswith(
        "Then 4 pieces go to 2 events, loading today, 2:00 PM"
    )


def test_avail_19_a_load_that_was_due_this_morning_is_plain_and_said_as_due(
    client, signed_in, office, dish
):
    signed_in()
    office.out({dish: 9}, at(10, 9), at(12, 9))
    waits = office.trip({dish: 2}, at(12, 14), at(13, 11), now=at(9, 9), booked=False)
    move_to(waits, Status.BOOKED, NOW)

    html = client.get("/").text

    assert "Waits for 1 piece from" in card_of(html, waits)
    assert "due back today, 9:00 AM" in card_of(html, waits)
    assert "hands__one--bad" not in html


def test_avail_17_and_19_what_is_late_or_short_is_red_and_only_the_worst_is_said(
    client, signed_in, office, dish
):
    signed_in()
    late = office.out({dish: 8}, at(7, 9), at(9, 11))
    waits = move_to(office.make({dish: 9}), Status.BOOKED, NOW)
    html = client.get("/").text
    assert card_of(html, waits).endswith(
        f"Waits for 7 pieces from {late.customer.name} 3 days late"
    )
    assert html.count("hands__one--bad") == 1

    tent = office.item(1, name="Tent")
    short = move_to(office.make({tent: 3, dish: 9}, day=26), Status.BOOKED, NOW)

    html = client.get("/").text
    assert card_of(html, short).endswith("2 pieces short, even if everything comes back Short")
    assert html_of_card(html, short).count("hands__one--bad") == 1


def test_home_2_the_button_says_how_many_more_and_brings_the_next_part(
    client, signed_in, office, dish
):
    signed_in()
    for day in (20, 30, 31):
        office.booked({dish: 1}, day=day)

    html = client.get("/").text
    assert html.count('<article class="event"') == 1
    assert "2 more events after Sat 26 Dec" in seen(html)
    # With no script it opens the page at the first new day.
    assert 'href="/?until=2027-01-09#day-2026-12-30"' in html

    part = client.get("/", {"until": "2027-01-09"}, headers=AN_ASK)
    assert "<html" not in part.text
    assert part["HX-Replace-Url"] == "/?until=2027-01-09"
    assert part.text.count('<article class="event"') == 3
    assert "events__later" not in part.text
    # What the list asks with next time, and the calendar of the same day.
    assert '<input type="hidden" name="until" value="2027-01-09">' in part.text
    assert 'id="home-calendar" hx-swap-oob="innerMorph"' in part.text


def test_home_7_the_calendar_moves_six_months_each_way_and_keeps_the_list(
    client, signed_in, office, dish
):
    signed_in()
    office.booked({dish: 1}, day=30)
    office.booked({dish: 1}, day=60)

    june = client.get("/", {"month": "2020-01", "until": "2027-01-23"}).text

    assert "June 2026" in june
    assert 'href="/?month=2026-07&amp;until=2027-01-23" aria-label="Next month"' in june
    assert (
        '<button class="btn btn--icon" type="button" aria-label="Previous month" disabled>' in june
    )
    assert 'class="btn calendar__today" href="/?until=2027-01-23"' in june
    assert "June 2027" in client.get("/", {"month": "2030-01"}).text


@pytest.mark.parametrize("asked", [{"month": "x"}, {"until": "x"}, {"until": "2026-02-31"}])
def test_an_address_that_names_no_day_opens_home(client, signed_in, asked):
    signed_in()

    assert "December 2026" in client.get("/", asked).text


def test_home_7_every_day_opens_its_box_and_today_has_the_ring(client, signed_in):
    signed_in()

    html = client.get("/").text

    assert html.count("calendar__day--ring") == 1
    ringed = re.search(r"<a [^>]*calendar__day--ring[^>]*>", html)[0]
    assert 'hx-get="/events/?day=2026-12-12" hx-target="#box" aria-current="date"' in ringed
    # A past day too.
    assert 'hx-get="/events/?day=2026-12-01" hx-target="#box"' in html


def test_home_3_the_words_of_a_day_for_each_role(client, signed_in, office, dish):
    office.trip({dish: 1}, at(18, 14), at(20, 11))

    def said(role, day):
        signed_in(role)
        html = client.get("/").text
        return words(re.search(rf'day=2026-12-{day}".*?</a>', html, re.S)[0].split(">", 1)[1])

    assert said(Role.OFFICE_STAFF, 20) == "Sun 20 Dec, 1 event 1"
    assert said(Role.OFFICE_STAFF, 18) == "Fri 18 Dec, 0 events"
    assert said(Role.GODOWN_MANAGER, 18) == "Fri 18 Dec, 1 load going out or coming back 1"
    assert said(Role.GODOWN_MANAGER, 11) == "Fri 11 Dec"


#: What the roles that see money hear about a day whose event is Back.
TO_MAKE = "Fri 11 Dec, 1 event, a final bill is still to make 1"


@pytest.mark.parametrize(
    ("role", "ninth", "tenth", "eleventh"),
    [
        (
            Role.OWNER,
            "Wed 9 Dec, 0 events, a load is not marked Out",
            "Thu 10 Dec, 1 event, a load is not back yet, a load is not marked Out 1",
            TO_MAKE,
        ),
        (Role.ACCOUNTANT, "Wed 9 Dec, 0 events", "Thu 10 Dec, 1 event 1", TO_MAKE),
        (Role.OFFICE_STAFF, "Wed 9 Dec, 0 events", "Thu 10 Dec, 1 event 1", TO_MAKE),
        (
            Role.GODOWN_MANAGER,
            "Wed 9 Dec, 1 load not marked Out 1",
            "Thu 10 Dec, 1 load not back yet, 2 loads not marked Out 3",
            "Fri 11 Dec",
        ),
    ],
)
def test_home_4_what_is_still_open_on_a_past_day_for_each_role(
    client, signed_in, office, dish, role, ninth, tenth, eleventh
):
    signed_in(role)
    office.out({dish: 1}, at(8, 9), at(10, 11))
    office.counted(office.out({dish: 1}, at(8, 9), at(11, 9)), now=at(11, 9))
    for leaves in (at(9, 14), at(10, 14), at(10, 15)):
        office.trip({dish: 1}, leaves, at(14, 11), now=at(8, 9))

    html = client.get("/").text

    signs = {9: "truck", 10: "truck"} if role in (Role.OWNER, Role.GODOWN_MANAGER) else {}
    if role != Role.GODOWN_MANAGER:
        signs[11] = "indian-rupee"
    for day, said in ((9, ninth), (10, tenth), (11, eleventh)):
        one = re.search(rf'<a href="/events/\?day=2026-12-{day:02}".*?</a>', html, re.S)[0]
        assert words(one) == said
        assert ("calendar__day--open" in one) == (day in signs)
        assert re.findall(r"icons\.svg#([\w-]+)", one) == ([signs[day]] if day in signs else [])
        assert "calendar__day--past" in one


def test_home_4_the_calendar_of_availability_has_no_sign(client, signed_in, office, dish):
    signed_in(Role.OWNER)
    office.out({dish: 1}, at(8, 9), at(10, 11))
    office.counted(office.out({dish: 1}, at(8, 9), at(9, 9)), now=at(9, 9))

    html = client.get(reverse("home:availability")).text

    assert "calendar__day--past" in html
    assert "calendar__day--open" not in html


# ---------------------------------------------------------------------------
# The box of an event


def stops_of(html):
    """The words of the three stops of the trip: loading, event, back."""
    trip = html[html.index('<ol class="steps"') : html.index("</ol>")]
    first = '<li class="steps__one'
    return [seen(first + one) for one in trip.split(first)[1:]]


GODOWNS_WORK = (Role.OWNER, Role.GODOWN_MANAGER)


@pytest.mark.parametrize("role", Role)
@pytest.mark.parametrize("leaves", [at(12, 14), at(11, 14)])
def test_home_5_mark_out_stands_at_the_loading_on_its_day_or_after(
    client, signed_in, office, dish, role, leaves
):
    signed_in(role)
    booking = office.trip({dish: 1}, leaves, at(14, 11), now=at(10, 9))

    html = event_box(client, booking, headers=AN_ASK).text

    loading, _event, back = stops_of(html)
    step = (
        " Print the Loading Sheet, tick it while loading, then mark Out in one step. "
        "Loading Sheet Mark Out"
    )
    assert loading.endswith(step) == (role in GODOWNS_WORK)
    assert back.endswith("11:00 AM")
    address = reverse("home:mark_out", args=[booking.pk])
    assert (f'hx-get="{address}" hx-target="#box"' in html) == (role in GODOWNS_WORK)
    assert (reverse("godown:loading_sheet", args=[booking.pk]) in html) == (role in GODOWNS_WORK)
    assert ("next-step" in html) == (role in GODOWNS_WORK)


@pytest.mark.parametrize("role", Role)
def test_home_5_nothing_is_said_before_its_day(client, signed_in, office, dish, role):
    signed_in(role)
    to_load = office.trip({dish: 1}, at(13, 0), at(14, 11))
    left = office.out({dish: 1}, at(11, 9), at(13, 0))

    for booking in (to_load, left):
        assert "next-step" not in event_box(client, booking).text


@pytest.mark.parametrize("role", Role)
@pytest.mark.parametrize("comes", [at(12, 23), at(11, 11)])
def test_home_5_the_return_check_stands_at_the_way_back_on_its_day_or_after(
    client, signed_in, office, dish, role, comes
):
    signed_in(role)
    booking = office.out({dish: 1}, at(9, 9), comes)

    html = event_box(client, booking, headers=AN_ASK).text

    loading, _event, back = stops_of(html)
    step = " Count everything against the Loading Sheet, in its order. Start the return check"
    assert back.endswith(step) == (role in GODOWNS_WORK)
    # The list of what was sent, for the customer to sign, from the moment that it left.
    assert loading.endswith("Delivery list") == (role in GODOWNS_WORK)
    for name in ("return_check", "delivery_list"):
        door = f'href="{reverse(f"godown:{name}", args=[booking.pk])}"'
        assert html.count(door) == (role in GODOWNS_WORK)
    assert "Mark Out" not in html


def test_home_5_and_godown_11_a_second_trip_goes_before_the_return_check(
    client, signed_in, office, dish
):
    signed_in(Role.GODOWN_MANAGER)
    booking = office.trip({dish: 4}, at(9, 9), at(12, 23), now=at(8, 9))
    office.leaves(booking, now=at(9, 9))
    office.change(booking, now=at(10, 9), pieces={dish.pk: Edit(4, 6)})

    html = event_box(client, booking).text

    loading, _event, back = stops_of(html)
    assert loading.endswith(
        "2 pieces wait for a second trip. Mark them Out when they leave. 2 Dish "
        "Loading Sheet Mark Out Delivery list"
    )
    assert back.endswith("11:00 PM")
    assert "return-check" not in html


def test_godown_5_the_box_says_when_the_loading_sheet_is_not_right_any_more(
    client, signed_in, office, dish
):
    booking = office.trip({dish: 1}, at(12, 14), at(14, 11), now=at(11, 9))
    print_sheet(*office.place, booking.pk, uuid.uuid7(), office.person, now=at(11, 10))
    said = "The Loading Sheet is not right any more."

    signed_in(Role.GODOWN_MANAGER)
    assert said not in seen(event_box(client, booking).text)
    office.change(booking, now=at(11, 11), changes={"site_manager": "Sample Manager"})
    html = event_box(client, booking).text
    assert said in stops_of(html)[0]
    assert html.count(f'href="{reverse("godown:loading_sheet", args=[booking.pk])}"') == 1
    signed_in(Role.OFFICE_STAFF)
    assert said not in seen(event_box(client, booking).text)


def test_home_5_a_late_load_it_waits_for_has_a_return_check_of_its_own(
    client, signed_in, office, dish
):
    """The two doors never lead to the same count."""
    signed_in(Role.GODOWN_MANAGER)
    late = office.out({dish: 8}, at(7, 9), at(9, 11))
    waits = move_to(office.make({dish: 12}, day=12, back_at=at(13, 9)), Status.BOOKED, NOW)

    html = event_box(client, waits).text

    counts = re.findall(r'href="(/godown/[^"]*/return-check/)"', html)
    assert counts == [reverse("godown:return_check", args=[late.pk])]
    assert "next-step" in html


def test_role_27_mark_out_over_home_comes_back_to_the_box(client, signed_in, office, dish):
    signed_in(Role.GODOWN_MANAGER)
    booking = office.trip({dish: 8}, at(12, 14), at(14, 11))
    address = reverse("home:mark_out", args=[booking.pk])
    back = reverse("home:event", args=[booking.pk])

    opened = client.get(address, headers=AN_ASK).text
    assert f'action="{address}" hx-post="{address}"' in opened
    assert f'<a class="btn btn--block" href="{back}" hx-get="{back}" hx-target="#box">' in opened
    load = re.search(r'name="load" value="([^"]+)"', opened)[1]

    # A count that is refused keeps the box, with its own address.
    line = office.rows(booking)[0]
    refused = client.post(address, {"load": load, f"line-{line.pk}": "x"}, headers=AN_ASK)
    assert refused.status_code == 422
    assert f'hx-post="{address}"' in refused.text

    saved = client.post(address, {"load": load, "everything": "yes"}, headers=AN_ASK)

    assert saved.status_code == 200
    assert "It is Out, with 8 pieces." in seen(saved.text)
    assert "Delivery list" in stops_of(saved.text)[0]
    assert "events-changed" in saved["HX-Trigger"]
    assert office.saved(booking).status == Status.OUT
    # A second tap says so, in the same box.
    again = client.post(address, {"load": load, "everything": "yes"}, headers=AN_ASK)
    assert "It was marked Out already." in seen(again.text)
    assert len(office.outs(booking)) == 1


def test_role_27_with_no_script_mark_out_comes_back_to_the_page_of_the_event(
    client, signed_in, office, dish
):
    signed_in(Role.OWNER)
    booking = office.trip({dish: 8}, at(12, 14), at(14, 11))
    address = reverse("home:mark_out", args=[booking.pk])
    load = re.search(r'name="load" value="([^"]+)"', client.get(address).text)[1]

    saved = client.post(address, {"load": load, "everything": "yes"}, follow=True)

    assert saved.redirect_chain == [(reverse("home:event", args=[booking.pk]), 302)]
    assert "It is Out, with 8 pieces." in seen(saved.text)


def test_a_load_that_was_cancelled_meanwhile_leads_to_its_page(client, signed_in, office, dish):
    """The box of an event is only for one that is booked or out (HOME-1)."""
    signed_in(Role.GODOWN_MANAGER)
    booking = office.trip({dish: 8}, at(12, 14), at(14, 11))
    address = reverse("home:mark_out", args=[booking.pk])
    load = re.search(r'name="load" value="([^"]+)"', client.get(address).text)[1]
    office.cancel(booking)

    answer = client.post(address, {"load": load, "everything": "yes"}, headers=AN_ASK)

    page = reverse("bookings:booking", args=[booking.pk])
    assert answer["HX-Redirect"] == page
    assert "alert" in client.get(page).text


def test_the_box_shows_the_card_opened_up(client, signed_in, office):
    signed_in()
    make_categories(office.business)
    categories = {one.name: one for one in Category.objects.for_business(office.business)}
    dish = office.item(160, name="Dish", category=categories["Serving Vessels"])
    cloth = office.item(400, name="Cloth", category=categories["Cloths"])
    office.venue.map_link = MAP
    office.venue.save()
    fountain = {"name": "Fountain", "lender": "Lotus", "pieces": 2, "rent": Decimal("2500")}
    booking = office.booked(
        {cloth: 40, dish: 8},
        day=13,
        loading_at=at(12, 14),
        setup_at=at(12, 16),
        site_manager="Sample Manager",
        service_staff=6,
        borrowed={uuid.uuid7(): fountain},
    )

    part = event_box(client, booking, headers=AN_ASK)
    said = seen(part.text)

    assert "<html" not in part.text
    assert said == (
        f"{office.customer.name} Wedding, Sun 13 Dec 2026 Tomorrow Booking 1001 "
        f"Place {office.venue} Map Share "
        "When Loading Today, Sat 12 Dec, 2:00 PM Setup at the place from 4:00 PM "
        "Event Tomorrow, Sun 13 Dec Back, expected Mon 14 Dec, 11:00 AM "
        "Load Pieces 50 in 3 items Of those, borrowed 2 Site manager Sample Manager "
        "Service staff needed 6 Show the items Hide the items "
        "Serving Vessels Dish 8 Cloths Cloth 40 "
        "Borrowed items Fountain From Lotus. Not our stock, goes back to them. 2 "
        "Open the booking"
    )
    assert f'href="{MAP}"' in part.text
    assert f'href="{reverse("bookings:booking", args=[booking.pk])}"' in part.text


@pytest.mark.parametrize("role", Role)
def test_home_8_a_load_that_nobody_marked_out_says_so_in_red_to_every_role(
    client, signed_in, office, dish, role
):
    signed_in(role)
    late = office.trip({dish: 2}, at(11, 9), at(13, 11), now=at(10, 9))
    # Due this morning: it can leave any moment.
    due = office.trip({dish: 2}, at(12, 8), at(14, 11), now=at(10, 9))
    red = '<b class="{} is-none">Not marked Out</b>'

    html = client.get("/").text

    assert "Loading Yesterday 9:00 AM Not marked Out Event" in card_of(html, late)
    assert red.format("trip__late") in html_of_card(html, late)
    assert "Not marked Out" not in card_of(html, due)
    assert red.format("steps__detail") in event_box(client, late).text
    assert "Not marked Out" not in event_box(client, due).text


def test_the_setup_says_its_day_when_the_load_leaves_on_another(client, signed_in, office, dish):
    signed_in()
    booking = office.booked({dish: 1}, day=14, loading_at=at(12, 20), setup_at=at(13, 8))

    assert "Setup at the place tomorrow, Sun 13 Dec, 8:00 AM" in seen(
        event_box(client, booking).text
    )


def test_a_day_of_another_year_has_its_year(client, signed_in, office, dish):
    signed_in()
    booking = office.booked({dish: 1}, first_day=on(31), last_day=on(33))

    said = seen(event_box(client, booking).text)

    assert "Event Thu 31 Dec to Sat 2 Jan 2027 Back, expected Sun 3 Jan 2027, 11:00 AM" in said


def test_avail_18_the_box_names_each_other_event_with_its_items(client, signed_in, office, dish):
    signed_in()
    first = office.trip({dish: 8}, at(12, 14), at(13, 11))
    second = office.trip({dish: 6}, at(13, 14), at(15, 11))

    giving, taking = (event_box(client, one).text for one in (first, second))

    who = office.customer.name
    assert (
        f"Hand-overs Then pieces go to {who} Booking 1002, loading tomorrow, Sun 13 Dec, 2:00 PM "
        "4 Dish"
    ) in seen(giving)
    assert (
        f"Hand-overs Waits for pieces from {who} Booking 1001, back tomorrow, Sun 13 Dec, 11:00 AM "
        "4 Dish"
    ) in seen(taking)
    assert f'class="hand-over" href="{reverse("bookings:booking", args=[first.pk])}"' in taking


def test_avail_19_a_problem_stands_first_in_the_box(client, signed_in, office, dish):
    signed_in()
    late = office.out({dish: 8}, at(7, 9), at(9, 11))
    waits = move_to(office.make({dish: 12}), Status.BOOKED, NOW)

    said = seen(event_box(client, waits, headers=AN_ASK).text)

    before_the_place = said[: said.index(" Place ")]
    assert "2 pieces short Not enough, even if everything comes back: 2 Dish" in before_the_place
    assert (
        f"Waits for 8 pieces, 3 days late Not back yet from {late.customer.name}, "
        f"booking {late.number}: 8 Dish"
    ) in before_the_place
    # Said once: a late load is no plain hand-over.
    assert "Hand-overs" not in said


@pytest.mark.parametrize(
    ("role", "said"),
    [
        (
            Role.GODOWN_MANAGER,
            "Add it once, and every booking at this place has it. Add a map link",
        ),
        (Role.ACCOUNTANT, "The office adds it. When"),
    ],
)
def test_role_46_a_place_with_no_map_link_says_who_adds_it(
    client, signed_in, office, dish, role, said
):
    signed_in(role)
    booking = office.booked({dish: 1})

    html = event_box(client, booking).text

    assert f"{office.venue} No map link yet. {said}" in seen(html)
    assert ("/map-link/" in html) == (role == Role.GODOWN_MANAGER)


@pytest.mark.parametrize("status", [Status.ESTIMATE, Status.BACK, Status.CANCELLED])
def test_an_event_that_is_not_coming_any_more_leads_to_its_page(client, signed_in, office, status):
    signed_in()
    dish = office.item()
    booking = office.make({dish: 1})
    if status != Status.ESTIMATE:
        booking.status = status
        booking.save()
    page = reverse("bookings:booking", args=[booking.pk])

    assert event_box(client, booking).url == page
    # A box never gets that page as a part of this one.
    assert event_box(client, booking, headers=AN_ASK)["HX-Redirect"] == page


def test_venue_3_a_map_link_added_over_home_comes_back_to_the_box(client, signed_in, office, dish):
    signed_in()
    booking = office.booked({dish: 1})
    address = reverse("home:map_link", args=[booking.pk])
    event_address = reverse("home:event", args=[booking.pk])

    form = client.get(address, headers=AN_ASK).text
    assert f'hx-post="{address}"' in form
    assert f'hx-get="{event_address}" hx-target="#box">Back</a>' in form
    typed = {"map_link": "nothing", "venue": office.venue.pk}
    assert client.post(address, typed, headers=AN_ASK).status_code == 422

    saved = client.post(address, {**typed, "map_link": MAP}, headers=AN_ASK)

    assert "Every booking at" in seen(saved.text)
    assert f'href="{MAP}"' in saved.text
    # The cards under the box get the sign too.
    assert "events-changed" in saved["HX-Trigger"]
    assert "events-changed from:body" in client.get("/").text


def test_venue_3_with_no_script_the_box_is_a_page_and_comes_back_to_it(
    client, signed_in, office, dish
):
    signed_in()
    booking = office.booked({dish: 1})

    saved = client.post(
        reverse("home:map_link", args=[booking.pk]), {"map_link": MAP, "venue": office.venue.pk}
    )

    assert saved.url == reverse("home:event", args=[booking.pk])
    office.venue.refresh_from_db()
    assert office.venue.map_link == MAP


# ---------------------------------------------------------------------------
# The box of a day


def test_home_6_each_row_opens_its_booking(client, signed_in, office, dish):
    signed_in()
    booking = office.booked({dish: 1})

    html = day_box(client, 20)

    assert seen(html) == (
        f"Sun 20 Dec 2026 20 Dec {office.customer.name} Wedding {office.venue} Booking 1001 "
        "Booked See what is free on this day"
    )
    assert f'href="{reverse("bookings:booking", args=[booking.pk])}"' in html
    assert 'href="/availability/?day=2026-12-20"' in html


def test_home_6_the_godown_manager_reads_what_each_load_does(client, signed_in, office, dish):
    signed_in(Role.GODOWN_MANAGER)
    office.trip({dish: 1}, at(20, 6), at(20, 23))
    office.trip({dish: 1}, at(19, 6), at(20, 11))
    office.trip({dish: 1}, at(20, 14), at(21, 11))

    said = seen(day_box(client, 20))

    assert re.findall(r"Goes out and comes back|Goes out|Comes back", said) == [
        "Goes out and comes back",
        "Comes back",
        "Goes out",
    ]


@pytest.mark.parametrize(
    ("role", "said"),
    [
        (Role.OWNER, "Balance due ₹1,000"),
        (Role.ACCOUNTANT, "Balance due ₹1,000"),
        (Role.OFFICE_STAFF, "Balance due ₹1,000"),
        (Role.GODOWN_MANAGER, ""),
    ],
)
def test_book_2_and_home_6_a_day_shows_what_is_due_to_a_role_that_sees_money(client, role, said):
    till = Till()
    till.bill(till.back({till.item(10, rent=Decimal(250)): 4}))
    client.force_login(MembershipFactory(branch=till.branch, role=role).user)

    shown = [seen(day_box(client, day)) for day in (12, 20)]

    if said:
        assert said in shown[1]
    else:
        # The load came back on the 12th.
        assert "Booking" in shown[0] or "Comes back" in shown[0] or "Back" in shown[0]
        assert not re.search("balance|₹|1,000", " ".join(shown), re.I)


def test_a_day_with_nothing_and_a_past_one(client, signed_in):
    signed_in()

    assert "Nothing on this day. See what is free on this day" in seen(day_box(client, 20))
    past = seen(day_box(client, 3))
    assert past.endswith("Nothing on this day.")


def test_role_43_the_accountant_gets_no_door_to_availability(client, signed_in):
    signed_in(Role.ACCOUNTANT)

    assert "/availability/" not in day_box(client, 20)


@pytest.mark.parametrize(
    ("role", "said"),
    [
        (Role.OWNER, "Booking 1001 Not back yet"),
        (Role.ACCOUNTANT, "Nothing on this day."),
        (Role.OFFICE_STAFF, "Nothing on this day."),
        (Role.GODOWN_MANAGER, "Comes back"),
    ],
)
def test_home_6_only_the_owner_also_gets_the_load_that_was_due_back_then(
    client, signed_in, office, dish, role, said
):
    signed_in(role)
    # Its event was two days before, so it is on this day only as a load.
    booking = office.booked({dish: 1}, day=9, back_at=at(11, 11), now=at(7, 9))
    move_to(booking, Status.OUT, at(8, 14))

    shown = seen(day_box(client, 11))

    assert said in shown
    assert ("Nothing on this day." in shown) == (role in (Role.ACCOUNTANT, Role.OFFICE_STAFF))
    assert ("Comes back" in shown) == (role == Role.GODOWN_MANAGER)


def test_home_6_a_late_load_says_what_to_do(client, signed_in, office, dish):
    signed_in(Role.OWNER)
    office.out({dish: 1}, at(8, 9), at(10, 11))

    assert "Until then its pieces stay held on every day." in seen(day_box(client, 10))
    assert "Until then" not in seen(day_box(client, 20))


@pytest.mark.parametrize(
    ("asked", "shown"),
    [
        ("", "Sat 12 Dec 2026"),
        ("x", "Sat 12 Dec 2026"),
        ("0001-01-01", "Mon 1 Jun 2026"),
        ("9999-12-31", "Wed 30 Jun 2027"),
    ],
)
@pytest.mark.parametrize("role", [Role.OWNER, Role.GODOWN_MANAGER])
def test_a_day_the_calendar_does_not_reach_shows_the_nearest(client, signed_in, role, asked, shown):
    signed_in(role)

    assert shown in seen(client.get(reverse("home:day"), {"day": asked}).text)


# ---------------------------------------------------------------------------
# No money


@pytest.mark.parametrize("role", Role)
def test_home_1_no_role_finds_money_on_home_or_in_the_box_of_an_event(
    client, signed_in, office, role
):
    signed_in(role)
    # Amounts that no running number of a name, a booking or a phone reaches.
    dish = office.item(10, name="Dish", rent=Decimal("98765"), purchase_price=Decimal("87654"))
    fountain = {
        "name": "Fountain",
        "lender": "Lotus",
        "pieces": 1,
        "rent": Decimal("76543"),
        "cost": Decimal("65432"),
    }
    booking = office.booked({dish: 3}, borrowed={uuid.uuid7(): fountain})
    office.out({dish: 3}, at(8, 9), at(10, 11))

    # Its next step is due, with every door of it (HOME-5).
    due = office.trip({dish: 1}, at(12, 14), at(14, 11))
    left = office.out({dish: 1}, at(9, 9), at(12, 9))

    pages = [client.get("/").text, day_box(client, 20), day_box(client, 10)]
    pages += [event_box(client, one).text for one in (booking, due, left)]

    for html in pages:
        inside = without_random_digits(main_of(html) if "<main" in html else html)
        assert not re.search(
            r"₹|&#8377;|\brent|money|amount|\bcost|\bpaid|balance|98,?765|87,?654|76,?543|65,?432",
            inside,
            re.I,
        )


def test_role_18_a_bill_to_make_is_said_only_to_a_role_that_sees_money(
    client, signed_in, office, dish
):
    booking = office.out({dish: 1}, at(8, 9), at(10, 11))
    move_to(booking, Status.BACK, at(10, 12))

    signed_in(Role.GODOWN_MANAGER)
    assert "Back" in seen(day_box(client, 10))
    assert "Bill" not in seen(day_box(client, 10))
    signed_in(Role.ACCOUNTANT)
    assert "Bill to make" in seen(day_box(client, 10))
