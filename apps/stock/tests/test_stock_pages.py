"""The pages of stock (docs/SCREENS.md; docs/rules/stock.md, docs/rules/roles.md).

The rules of the items, the counts and the prices are tested at the services and selectors. Here:
the pages, with htmx and without, and what each role gets on them.
"""

import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from apps.core.tests.page_reader import boxes_of, main_of, notices, words
from apps.stock.holds import HoldKind
from apps.stock.models import Category, CountChange, Item, NameChange, Price, PriceChange, Why
from apps.stock.selectors import pieces_owned
from apps.stock.services import CATEGORIES, change_count, edit_item, make_categories
from apps.stock.tests.factories import CountChangeFactory, ItemFactory, item_with
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

LIST = "/stock/"
IN_A_BOX = {"HX-Request": "true"}

OWNER, ACCOUNTANT = Role.OWNER, Role.ACCOUNTANT
OFFICE, GODOWN = Role.OFFICE_STAFF, Role.GODOWN_MANAGER

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in(client, business, branch):
    """Signs this browser in as a person of the business with this role."""

    def sign_in(role=OWNER):
        member = MembershipFactory(business=business, branch=branch, role=role)
        client.force_login(member.user)
        return member.user

    return sign_in


@pytest.fixture
def categories(business):
    make_categories(business)
    return {one.name: one for one in Category.objects.for_business(business)}


@pytest.fixture
def dish(branch, categories):
    return item_with(
        160,
        branch,
        name="Chafing dish, steel",
        category=categories["Serving Vessels"],
        rent=Decimal("180"),
        purchase_price=Decimal("3217"),
    )


def address(name, item, *more):
    return reverse(f"stock:{name}", args=[item.pk, *more])


# ---------------------------------------------------------------------------
# The list


@pytest.mark.parametrize("role", [OWNER, ACCOUNTANT])
def test_stock_15_and_role_12_the_owner_and_the_accountant_see_what_was_paid(
    client, signed_in, dish, role
):
    signed_in(role)

    assert "Bought for ₹5,14,720 in all." in words(client.get(LIST).text)
    for page in [LIST, address("item", dish)]:
        assert "3,217" in client.get(page).text


@pytest.mark.parametrize("role", [OFFICE, GODOWN])
def test_stock_15_and_role_12_no_page_sends_a_purchase_price_to_another_role(
    client, signed_in, business, person, dish, role
):
    ItemFactory(business=business, purchase_price=None)
    edit_item(business, dish.pk, person, changes={"purchase_price": Decimal("3218")})
    signed_in(role)
    forms = [
        address("edit_item", dish),
        address("set_photo", dish),
        reverse("stock:new_item", args=[uuid.uuid7()]),
        address("count", dish, uuid.uuid7()),
    ]

    def assert_no_price_in(answer):
        # The same digits can stand by chance inside a random key of the page.
        price = r"(?<![\w-])3,?21[78](?![\w-])"
        words_of_it = "Bought (for|at)|no purchase price|purchase_price"
        said = re.search(f"{price}|{words_of_it}", answer.text)
        assert not said, (answer.request["PATH_INFO"], said)

    for page in [LIST, address("item", dish), *forms]:
        answer = client.get(page)
        # Only the page Change the count is not open to every role here (ROLE-17).
        assert answer.status_code == 200 or (role, page) == (OFFICE, forms[-1])
        assert_no_price_in(answer)
    # The same boxes come back when a form is refused.
    for page in forms:
        answer = client.post(page, {"name": "", "purchase_price": "x"}, headers=IN_A_BOX)
        assert answer.status_code == (403 if (role, page) == (OFFICE, forms[-1]) else 422)
        assert_no_price_in(answer)


def test_stock_16_the_items_with_no_purchase_price_are_named_at_the_top(client, signed_in, branch):
    signed_in(ACCOUNTANT)
    for n in range(1, 11):
        item_with(1, branch, name=f"Tray {n:02}", purchase_price=None)

    said = words(client.get(LIST).text)

    # Many are named in part: each one also says it on its own row.
    assert "10 items have no purchase price yet: Tray 01, Tray 02," in said
    assert "Tray 08 and 2 more. A broken or missing piece" in said
    assert said.count("No purchase price yet") == 10


def test_stock_15_what_it_was_bought_for_says_when_a_price_is_missing(client, signed_in, branch):
    signed_in(ACCOUNTANT)
    item_with(10, branch, name="Tray", purchase_price=Decimal("450"))
    # We own none of these, so nothing is missing from the sum.
    ladle = ItemFactory(business=branch.business, name="Ladle", purchase_price=None)
    assert "Bought for ₹4,500 in all." in words(client.get(LIST).text)

    CountChangeFactory(branch=branch, item=ladle, pieces=1)

    assert "11 pieces. Bought for at least ₹4,500." in words(client.get(LIST).text)


def test_an_empty_stock_says_where_to_start(client, signed_in):
    signed_in()

    html = client.get(LIST).text

    assert "No items yet" in html
    assert "Add item" in html


def test_stock_20_the_search_as_it_is_typed_gets_only_what_changes(
    client, signed_in, branch, categories, dish
):
    signed_in()
    item_with(30, branch, name="Buffet counter, steel", category=categories["Counters"])
    vessels = categories["Serving Vessels"].pk
    asked = {"q": " steel  dish ", "category": vessels}

    page = client.get(LIST, asked)
    part = client.get(LIST, asked, headers=IN_A_BOX)

    for answer in [page, part]:
        assert "Chafing <mark>dish</mark>, <mark>steel</mark>" in answer.text
        assert "Buffet counter" not in answer.text
        assert "Showing 1 of 2 items." in answer.text
    assert "<html" not in part.text
    # A reload keeps the search, and Back gets no extra step for each letter.
    assert part["HX-Replace-Url"] == f"/stock/?q=steel+dish&category={vessels}"
    # The answer names the places it changes, and each is on the page.
    places = set(re.findall(r'id="([^"]+)" hx-swap-oob', part.text))
    assert places == {"stock-sums", "stock-chips", "stock-found", "stock-add"}
    assert places <= set(re.findall(r'\bid="([^"]+)"', page.text))


@pytest.mark.parametrize("role", [OWNER, ACCOUNTANT])
def test_every_place_the_answer_changes_is_on_an_empty_page_too(client, signed_in, role):
    signed_in(role)

    page, part = client.get(LIST).text, client.get(LIST, headers=IN_A_BOX).text

    places = set(re.findall(r'id="([^"]+)" hx-swap-oob', part))
    assert places <= set(re.findall(r'\bid="([^"]+)"', page))
    # The Accountant adds no items (ROLE-13).
    assert ("stock-add" in places) == ("Add item" in page) == (role == OWNER)


def test_stock_20_a_chip_keeps_the_search_and_the_search_keeps_the_chip(
    client, signed_in, categories, dish
):
    signed_in()
    vessels = categories["Serving Vessels"].pk

    html = client.get(LIST, {"q": "steel", "category": vessels}).text

    assert re.search(
        rf'href="/stock/\?q=steel&amp;category={vessels}" aria-current="true">Serving Vessels', html
    )
    assert f'type="hidden" name="category" value="{vessels}"' in html
    # Clear the search stays in the category.
    assert f'class="search__clear" href="/stock/?category={vessels}"' in html


def test_stock_21_a_match_in_another_category_is_one_tap_away(client, signed_in, categories, dish):
    signed_in()

    html = client.get(LIST, {"q": "chafing", "category": categories["Cloths"].pk}).text

    assert 'No item in Cloths matches "chafing". 1 item in another category does.' in words(
        html
    ).replace("&quot;", '"')
    assert '<a class="btn btn--primary" href="/stock/?q=chafing">Look in all categories' in html


def test_an_empty_category_says_so(client, signed_in, categories, dish):
    signed_in()

    for headers in [None, IN_A_BOX]:
        html = client.get(LIST, {"category": categories["Cloths"].pk}, headers=headers).text

        assert "No item is in this category yet." in html
        assert "matches" not in html
        assert '<a class="btn" href="/stock/">See every item</a>' in html


def test_a_search_that_finds_nothing_says_so_with_a_way_back(client, signed_in, dish):
    signed_in()

    # The whole page, and what the search asks for as it is typed.
    for headers in [None, IN_A_BOX]:
        html = client.get(LIST, {"q": "zz"}, headers=headers).text

        assert "Nothing matched" in html
        assert '<a class="btn" href="/stock/">Clear the search</a>' in html


def test_missing_and_broken_pieces_show_on_the_row(client, signed_in, dish, hold_pieces):
    signed_in()
    hold_pieces(dish, 2, HoldKind.MISSING)
    hold_pieces(dish, 1, HoldKind.BROKEN)

    assert "2 missing, 1 broken" in words(client.get(LIST).text).replace(" ,", ",")


def test_stock_4_every_sign_of_a_category_is_in_the_sprite():
    sprite = (settings.BASE_DIR / "static/icons/icons.svg").read_text(encoding="utf-8")

    assert {sign for _name, sign in CATEGORIES} <= set(re.findall(r'<symbol id="([^"]+)"', sprite))


# ---------------------------------------------------------------------------
# An item's box


@pytest.mark.parametrize(
    ("role", "steps"),
    [
        (OWNER, ["Change the count", "Edit the item"]),
        (ACCOUNTANT, ["Edit the item"]),
        (OFFICE, ["Edit the item"]),
        (GODOWN, ["Change the count", "Edit the item"]),
    ],
)
def test_role_8_the_item_box_shows_each_role_its_own_steps(client, signed_in, dish, role, steps):
    signed_in(role)

    row = re.search(r'item-actions">(.*?)</div>', client.get(address("item", dish)).text, re.S)

    assert re.findall(r"</svg>([^<]+)</a>", row.group(1)) == steps


def test_avail_9_and_10_the_box_says_where_the_pieces_are_in_words_too(
    client, signed_in, dish, hold_pieces
):
    signed_in()
    now = timezone.now()
    hold_pieces(dish, 90, HoldKind.BOOKED, ends=now + timedelta(days=2))
    hold_pieces(dish, 68, HoldKind.OUT)
    hold_pieces(dish, 1, HoldKind.BROKEN)

    said = words(client.get(address("item", dish)).text)

    assert (
        "Available 1 few left Held for bookings 90 Out at events 68 Missing or broken 1 Owned 160"
        in said
    )
    held = said.split("Who has them")[1].split("Available, day by day")[0]
    assert held.count("Sample Events Booking 1001") == 3
    # Those out first, and what did not come back whole last.
    assert held.index("68 Out") < held.index("90 Booked") < held.index("1 Broken")


def test_who_has_them_says_both_days_of_a_trip_and_one_day_once(
    client, signed_in, dish, hold_pieces
):
    signed_in()
    leaves = timezone.localtime().replace(hour=9, minute=0) + timedelta(days=1)
    day_after = leaves + timedelta(days=1)
    hold_pieces(dish, 5, HoldKind.BOOKED, starts=leaves, ends=leaves + timedelta(hours=8))
    hold_pieces(dish, 7, HoldKind.BOOKED, starts=leaves, ends=day_after)

    said = words(client.get(address("item", dish), {"day": f"{leaves:%Y-%m-%d}"}).text)

    held = said.split("Who has them")[1]
    first, last = (f"{day:%a} {day.day} {day:%b}" for day in (leaves, day_after))
    assert f"Booking 1001 {first} 5 Booked" in held
    assert f"Booking 1001 {first} to {last} 7 Booked" in held


def test_avail_9_a_short_day_says_so_in_red(client, signed_in, dish, hold_pieces):
    signed_in()
    hold_pieces(dish, 165, HoldKind.BOOKED)

    said = words(client.get(address("item", dish)).text)

    assert "Available 0 none left" in said
    assert "5 short. Bookings hold more pieces than you own on this day." in said


@pytest.mark.parametrize("day", ["", "tomorrow", "2026-02-31", "0001-01-01"])
def test_avail_11_a_day_that_is_none_shows_today(client, signed_in, dish, day):
    signed_in()

    html = client.get(address("item", dish), {"day": day}).text

    assert "Today, " in html


def test_the_box_opens_on_the_day_it_is_asked_for(client, signed_in, dish):
    signed_in()
    day = timezone.localdate() + timedelta(days=9)

    html = client.get(address("item", dish), {"day": day.isoformat()}).text

    assert "Today, " not in html
    picked = html.split("days__one--picked")[1]
    # Its weekday is only for a screen reader: the row of weekdays is for the eye.
    assert picked.startswith(f'"><span><span class="sr-only">{day:%a} </span>{day.day}<')


def test_the_day_of_the_box_stays_through_the_boxes_that_open_from_it(client, signed_in, dish):
    """From Availability the box opens on the picked day. Changing the count, Back and Close
    lead to the item on that day again."""
    signed_in()
    day = f"?day={timezone.localdate() + timedelta(days=9)}"
    count, edit = address("count", dish, uuid.uuid7()), address("edit_item", dish)
    box = client.get(address("item", dish) + day).text

    for name in ("count", "edit", "photo"):
        links = set(re.findall(rf'"(/stock/{dish.pk}/{name}/[^"]*)"', box))
        assert links
        assert all(link.endswith(day) for link in links)
    for name in (count, edit):
        html = client.get(name + day).text
        assert html.count(f'"{name}{day}"') == 2
        # Back, which htmx follows too, and Close.
        assert html.count(f'"{address("item", dish)}{day}"') == 3
    sent = {"way": "in", "pieces": "5", "why_in": Why.BOUGHT, "why_out": Why.LOST}
    saved = client.post(count + day, sent, headers=IN_A_BOX)
    assert "Today, " not in saved.text
    assert "In stock now" not in saved.text
    # A page of its own goes on to the item on that day too.
    sent = boxes_of(client.get(edit).text, "edit-item")
    assert client.post(edit + day, sent).url == address("item", dish) + day
    # With no day, or one that is none, nothing is kept.
    assert "day=" not in client.get(address("item", dish), {"day": "tomorrow"}).text


def test_stock_11_every_count_change_shows_newest_first_with_who_and_why(
    client, signed_in, business, branch, dish
):
    user = signed_in()
    for pieces in range(1, 5):
        change_count(
            business, branch, uuid.uuid7(), user, item=dish, pieces=pieces, why=Why.LOST, note="Tea"
        )

    said = words(client.get(address("item", dish)).text)
    changes = said.split("Count changes")[1]

    today = date_format(timezone.localdate())
    assert changes.strip().startswith(f"\N{MINUS SIGN}4 Lost {user.first_name}, {today} Tea")
    assert "Tea 150 in stock" in changes
    # The first four, then the rest behind one tap.
    assert changes.index("Show all 5 changes") < changes.index("160 First count")


def test_stock_14_every_price_change_shows_with_who_and_what_it_was(
    client, signed_in, business, dish
):
    user = signed_in()
    edit_item(business, dish.pk, user, changes={"rent": Decimal("200.50")})
    edit_item(business, dish.pk, user, changes={"purchase_price": None})

    said = words(client.get(address("item", dish)).text).split("Price changes")[1]

    assert said.index("Purchase price") < said.index("Rent")
    assert f"Rent {user.first_name}, {date_format(timezone.localdate())} " in said
    assert "₹200.50 was ₹180" in said
    assert "Not set was ₹3,217" in said


def test_stock_24_a_name_that_was_used_again_at_a_lower_rent_says_who_did_it(
    client, signed_in, business, dish
):
    # Office Staff may not lower a saved rent (ROLE-15), but may rename an item and add another.
    staff = signed_in(OFFICE)
    opened = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")
    client.post(address("edit_item", dish), {**opened, "name": "Old dish"})
    boxes = {"name": "Chafing dish, steel", "category": dish.category_id, "pieces": "1"}
    client.post(reverse("stock:new_item", args=[uuid.uuid7()]), {**boxes, "rent": "1"})

    assert Item.objects.for_business(business).count() == 2
    kept = NameChange.objects.for_business(business).get()
    assert (kept.item, kept.made_by) == (dish, staff)
    assert (kept.old_name, kept.new_name) == ("Chafing dish, steel", "Old dish")


@pytest.mark.parametrize("role", Role)
def test_stock_24_the_old_names_stand_at_the_end_of_the_box(
    client, signed_in, business, branch, dish, role
):
    user = signed_in(role)
    tray = item_with(1, branch, name="Tray")
    edit_item(business, tray.pk, user, changes={"name": "Tray, oval"})
    assert "Old names" not in client.get(address("item", dish)).text
    edit_item(business, dish.pk, user, changes={"rent": Decimal("200")})
    for name in ("Steel dish", "Dish, 6 litre"):
        edit_item(business, dish.pk, user, changes={"name": name})

    said = words(main_of(client.get(address("item", dish)).text)).split("Price changes")[1]

    until = f"Until {date_format(timezone.localdate())}, changed by {user.first_name}"
    # The newest first, and the name of now only at the top of the box.
    assert said.endswith(f"Old names Steel dish {until} Chafing dish, steel {until}")


@pytest.mark.parametrize("name", ["item", "edit_item", "count", "new_item"])
def test_a_box_is_only_its_part_for_htmx_and_a_page_by_its_address(client, signed_in, dish, name):
    signed_in()
    keys = {"item": [dish.pk], "edit_item": [dish.pk], "new_item": [uuid.uuid7()]}
    where = reverse(f"stock:{name}", args=keys.get(name, [dish.pk, uuid.uuid7()]))

    in_a_box, page = client.get(where, headers=IN_A_BOX).text, client.get(where).text

    assert "<html" not in in_a_box
    for html in [in_a_box, page]:
        ids = re.findall(r'\bid="([^"]+)"', html)
        assert ids.count("box-title") == 1
        assert len(ids) == len(set(ids))


def test_a_name_and_a_note_are_shown_as_typed_never_as_html(client, signed_in, branch):
    signed_in()
    item = item_with(5, branch, name="<b>Tray</b> & lid")
    CountChangeFactory(branch=branch, item=item, note="<i>new</i>")

    for page in [LIST, address("item", item), address("edit_item", item)]:
        html = client.get(page).text
        assert "&lt;b&gt;Tray&lt;/b&gt; &amp; lid" in html
        assert "<b>Tray" not in html
        assert "<i>new" not in html


# ---------------------------------------------------------------------------
# Adding an item


@pytest.fixture
def adds(client, categories):
    """Sends the form of a new item, with any box changed by the test."""

    def send(key=None, headers=None, **typed):
        boxes = {
            "name": "Serving tray, steel",
            "category": categories["Serving Vessels"].pk,
            "pieces": "300",
            "rent": "25",
            "purchase_price": "450",
        } | typed
        where = reverse("stock:new_item", args=[key or uuid.uuid7()])
        return client.post(where, boxes, headers=headers)

    return send


def items(business):
    return Item.objects.for_business(business)


def test_stock_1_an_item_is_added_and_the_list_opens_at_its_row(
    client, signed_in, adds, business, branch
):
    signed_in()
    key = uuid.uuid7()

    response = adds(key)

    item = items(business).get(pk=key)
    assert (item.rent, item.purchase_price) == (Decimal("25"), Decimal("450"))
    assert pieces_owned(business, branch, [item])[key] == 300
    assert response.url == f"/stock/?added={key}#item-{key}"
    assert notices(response) == ["Saved. Serving tray, steel is in the stock list."]
    html = client.get(response.url).text
    # It is said right over the new row, where the page opens, and nowhere else.
    row = html[html.index(f'<li id="item-{key}">') :].partition("</li>")[0]
    before, new_row = row.split('<a class="ledger__row stock-row is-new"')
    assert words(before).endswith("Saved. Serving tray, steel is in the stock list.")
    assert "Serving tray, steel" in new_row
    assert html.count("Saved. Serving tray") == 1
    # From a box over the page, the whole page goes on.
    assert adds(name="Ladle", headers=IN_A_BOX)["HX-Redirect"].startswith("/stock/?added=")


@pytest.mark.parametrize("query", ["added={key}&q=ladle", "added=nothing"])
def test_what_was_saved_is_said_at_the_top_when_its_row_is_not_there(
    client, signed_in, adds, query
):
    signed_in()
    key = uuid.uuid7()
    adds(key)

    html = client.get(f"{LIST}?{query.format(key=key)}").text

    assert html.count("Saved. Serving tray") == 1
    assert html.index("Saved. Serving tray") < html.index("<h1>")


def test_only_the_word_of_the_new_item_stands_at_its_row(client, signed_in, dish, adds):
    """The page stays open at that address, also when it is time to sign in again. Then the page
    says who signed in, and that must be seen at once."""
    signed_in()
    opened = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")
    key = uuid.uuid7()
    adds(key)
    client.post(address("edit_item", dish), opened)

    html = client.get(f"{LIST}?added={key}").text

    assert html.index("Nothing changed, so nothing was saved.") < html.index("<h1>")
    assert html.index(f'<li id="item-{key}">') < html.index("Saved. Serving tray")


@pytest.mark.parametrize("role", [OFFICE, GODOWN])
def test_role_13_and_role_9_a_role_that_may_not_set_the_price_never_does(
    signed_in, adds, business, role
):
    signed_in(role)

    adds(purchase_price="999")

    assert items(business).get().purchase_price is None


def test_save_and_add_another_opens_an_empty_form_in_the_same_category(
    client, signed_in, adds, business, categories
):
    signed_in()
    cloths = str(categories["Cloths"].pk)

    in_a_box = adds(then="next", category=cloths, headers=IN_A_BOX)
    on_a_page = client.get(adds(then="next", category=cloths, name="Ladle").url)

    assert items(business).count() == 2
    for answer in [in_a_box, on_a_page]:
        boxes = boxes_of(answer.text, "new-item")
        assert (boxes["name"], boxes["pieces"], boxes["category"]) == ("", "", cloths)
        assert "is in the stock list. Now the next one." in answer.text
    # The list under the box hears of it.
    assert "stock-changed" in in_a_box["HX-Trigger"]
    # Its form has a key of its own.
    assert "Serving tray" not in str(boxes_of(in_a_box.text, "new-item"))


def test_after_save_and_add_another_the_lists_own_button_opens_a_new_form(
    client, signed_in, adds, categories
):
    signed_in()
    cloths = str(categories["Cloths"].pk)
    link = re.compile(r'hx-get="(/stock/new/([^/"]+)/[^"]*)"')
    used = link.search(client.get(LIST).text).group(2)
    adds(used, then="next", headers=IN_A_BOX)

    # The list under the box asks for itself again.
    listed = client.get(LIST, {"category": cloths}, headers=IN_A_BOX).text
    address, key = link.search(listed).groups()
    opened = client.get(address, headers=IN_A_BOX)

    assert key != used
    boxes = boxes_of(opened.text, "new-item")
    assert (boxes["name"], boxes["category"]) == ("", cloths)


def test_stock_4_the_forms_of_an_item_offer_the_categories_in_the_one_order(
    client, signed_in, dish
):
    signed_in()

    for page in [reverse("stock:new_item", args=[uuid.uuid7()]), address("edit_item", dish)]:
        offered = re.findall(r'choice-card__name">([^<]+)<', client.get(page).text)
        assert offered == ["Counters", "Serving Vessels", "Cloths", "Premium"]


def test_a_new_item_opens_in_the_category_of_the_list(client, signed_in, categories, dish):
    signed_in()
    cloths = str(categories["Cloths"].pk)

    link = re.search(
        r'href="(/stock/new/[^"]+)"', client.get(LIST, {"category": cloths}).text
    ).group(1)
    usual = client.get(reverse("stock:new_item", args=[uuid.uuid7()]))

    assert boxes_of(client.get(link).text, "new-item")["category"] == cloths
    # With no category chosen, the usual one is picked already.
    assert boxes_of(usual.text, "new-item")["category"] == str(categories["Serving Vessels"].pk)


def test_stock_3_a_taken_name_is_refused_beside_its_box_and_nothing_typed_is_lost(
    signed_in, adds, business, dish
):
    signed_in()

    refused = adds(name="chafing  DISH, steel", headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "The stock already has an item with this name." in refused.text
    boxes = boxes_of(refused.text, "new-item")
    assert (boxes["name"], boxes["pieces"], boxes["rent"]) == ("chafing  DISH, steel", "300", "25")
    assert re.search(r'<input[^>]*name="name"[^>]*autofocus', refused.text)
    assert items(business).count() == 1


def test_a_wrong_box_says_what_to_type(signed_in, adds, business):
    signed_in()

    refused = adds(name=" ", category="", pieces="1,00", rent="2,95")

    said = words(refused.text)
    assert "Type the item's name." in said
    assert "Pick a category." in said
    assert "Type the pieces as a whole number, like 48, with no commas." in said
    assert "Type the amount in numbers, like 2950.50, with no commas." in said
    assert not items(business).exists()


def test_bus_5_a_category_of_another_business_is_refused(signed_in, adds, business):
    signed_in()

    refused = adds(category=ItemFactory().category_id)

    assert refused.status_code == 422
    assert "Pick a category." in refused.text


def test_stock_3_items_with_nearly_the_same_name_show_while_it_is_typed(client, signed_in, dish):
    signed_in()
    where = reverse("stock:new_item", args=[uuid.uuid7()])

    typed = client.get(where, {"name": "chafing"}, headers=IN_A_BOX).text

    assert "Already in the stock: Chafing dish, steel" in words(typed)
    assert "<form" not in typed
    assert client.get(where, {"name": "zz"}, headers=IN_A_BOX).text.strip() == ""
    # The last ask can come after its form is saved. It moves nothing.
    late = client.get(
        reverse("stock:new_item", args=[dish.pk]), {"name": "chafing"}, headers=IN_A_BOX
    )
    assert (late.status_code, "HX-Redirect" in late) == (200, False)


def test_stock_1_the_same_form_sent_twice_adds_one_item_and_both_answers_say_so(
    signed_in, adds, business, branch
):
    signed_in()
    key = uuid.uuid7()

    answers = [adds(key), adds(key, name=" Serving  tray, steel")]

    assert pieces_owned(business, branch, items(business)) == {key: 300}
    assert answers[0].url == answers[1].url
    assert notices(answers[1])[-1] == "Saved. Serving tray, steel is in the stock list."


@pytest.mark.parametrize(
    "typed", [{"name": "Ladle"}, {"pieces": "301"}, {"rent": "26"}, {"purchase_price": ""}]
)
def test_an_old_form_brought_back_by_back_says_nothing_new_was_saved(
    client, signed_in, adds, business, branch, typed
):
    signed_in()
    key = uuid.uuid7()
    adds(key)

    response = adds(key, **typed)

    assert response.url == LIST
    assert "Nothing new was saved: this form already added Serving tray" in notices(response)[-1]
    assert items(business).get().rent == Decimal("25")
    assert pieces_owned(business, branch, items(business)) == {key: 300}
    # Its address opens the list, never a form that can save nothing.
    assert client.get(reverse("stock:new_item", args=[key])).url == LIST


# ---------------------------------------------------------------------------
# Editing an item


@pytest.mark.parametrize(
    ("role", "boxes"),
    [
        (OWNER, {"name", "category", "rent", "purchase_price"}),
        (ACCOUNTANT, {"rent", "purchase_price"}),
        (OFFICE, {"name", "category"}),
        (GODOWN, {"name", "category"}),
    ],
)
def test_role_14_15_16_and_9_each_role_changes_only_its_own_boxes(
    client, signed_in, categories, dish, role, boxes
):
    signed_in(role)
    typed = {
        "name": "Chafing dish, copper",
        "category": categories["Premium"].pk,
        "rent": "200",
        "purchase_price": "4000",
    }
    before = {name: getattr(dish, name) for name in typed}

    held = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")
    client.post(address("edit_item", dish), {**held, **typed})

    assert held.keys() == {"csrfmiddlewaretoken"} | boxes | {f"initial-{name}" for name in boxes}
    dish.refresh_from_db()
    assert {name for name in typed if getattr(dish, name) != before[name]} == boxes


def test_two_people_with_one_item_open_never_undo_each_others_work(
    client, signed_in, business, person, dish
):
    signed_in()
    opened = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")
    edit_item(business, dish.pk, person, changes={"rent": Decimal("200")})

    # This page still holds the old rent, and fixes only the name.
    client.post(address("edit_item", dish), {**opened, "name": "Chafing dish, 8 litre"})

    dish.refresh_from_db()
    assert (dish.name, dish.rent) == ("Chafing dish, 8 litre", Decimal("200"))
    assert PriceChange.objects.for_business(business).count() == 1


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ({"rent": "1250.50"}, "Saved. New estimates use ₹1,250.50 a piece."),
        ({"purchase_price": ""}, "Saved. Chafing dish, steel is changed."),
        ({"rent": "180.00"}, "Nothing changed, so nothing was saved."),
    ],
)
def test_an_edit_says_what_was_saved(client, signed_in, business, dish, typed, said):
    signed_in(ACCOUNTANT)
    opened = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")

    response = client.post(address("edit_item", dish), {**opened, **typed})

    assert response.url == address("item", dish)
    assert notices(response) == [said]
    changes = PriceChange.objects.for_business(business)
    assert [change.price for change in changes] == (
        [] if "Nothing" in said else [Price.RENT if "rent" in typed else Price.PURCHASE_PRICE]
    )


def test_a_save_in_a_box_answers_with_the_item_as_it_is_now(client, signed_in, dish):
    signed_in()
    opened = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")

    answer = client.post(address("edit_item", dish), {**opened, "rent": "200"}, headers=IN_A_BOX)

    assert "<html" not in answer.text
    assert "Saved. New estimates use ₹200 a piece." in answer.text
    assert "Where the pieces are" in answer.text
    assert "stock-changed" in answer["HX-Trigger"]
    # Said once: the next page does not say it again.
    assert "New estimates use" not in client.get(LIST).text


def test_a_refused_edit_keeps_what_was_typed_and_what_the_page_opened_with(client, signed_in, dish):
    signed_in()
    opened = boxes_of(client.get(address("edit_item", dish)).text, "edit-item")

    refused = client.post(address("edit_item", dish), {**opened, "name": "", "rent": "0"})

    assert refused.status_code == 422
    assert "Type an amount above zero." in refused.text
    again = boxes_of(refused.text, "edit-item")
    assert (again["name"], again["rent"]) == ("", "0")
    assert (again["initial-name"], again["initial-rent"]) == ("Chafing dish, steel", "180")
    assert again["initial-category"] == again["category"] == str(dish.category_id)


# ---------------------------------------------------------------------------
# Changing the count


@pytest.fixture
def counts(client, dish):
    """Sends the form of a count change, with any box changed by the test."""

    def send(key=None, headers=None, **typed):
        boxes = {
            "way": "in",
            "why_in": "bought",
            "why_out": "broken",
            "pieces": "20",
            "note": "",
        } | typed
        return client.post(address("count", dish, key or uuid.uuid7()), boxes, headers=headers)

    return send


@pytest.fixture
def owned(business, branch, dish):
    return lambda: pieces_owned(business, branch, [dish])[dish.pk]


def last_change(business):
    changes = CountChange.objects.for_business(business)
    return changes.order_by("made_at", "pk").last()


@pytest.mark.parametrize(
    ("typed", "pieces", "why", "said"),
    [
        ({"why_in": "found", "note": " On the shelf "}, 20, Why.FOUND, "180 pieces"),
        ({"way": "out", "why_out": "fewer"}, -20, Why.FEWER, "140 pieces"),
        ({"way": "out", "pieces": "159"}, -159, Why.BROKEN, "1 piece"),
    ],
)
def test_stock_7_and_role_17_the_godown_manager_changes_the_count_with_why(
    signed_in, counts, business, owned, typed, pieces, why, said
):
    user = signed_in(GODOWN)

    response = counts(**typed)

    change = last_change(business)
    assert (change.pieces, change.why, change.made_by) == (pieces, why, user)
    assert change.note == typed.get("note", "").strip()
    assert owned() == 160 + pieces
    assert notices(response) == [f"Saved. Chafing dish, steel: {said} in stock now."]


def test_stock_7_the_hidden_reasons_of_the_other_way_are_never_refused(signed_in, counts, business):
    signed_in()

    counts(why_out="no such reason")

    assert last_change(business).why == Why.BOUGHT


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ({"pieces": ""}, "Type how many pieces, like 20."),
        ({"pieces": "0"}, "Type at least 1 piece."),
        ({"way": ""}, "Pick one: add pieces, or take them out."),
        ({"why_in": ""}, "Pick why."),
        # A reason goes one way, and the system's own are nobody's to pick.
        ({"why_in": "lost"}, "Select a valid choice."),
        ({"why_in": "first"}, "Select a valid choice."),
    ],
)
def test_stock_7_a_wrong_box_is_refused_in_words(signed_in, counts, owned, typed, said):
    signed_in()

    refused = counts(**typed)

    assert refused.status_code == 422
    assert said in refused.text
    assert owned() == 160


def test_stock_9_pieces_that_are_out_cannot_be_taken_out(
    client, signed_in, counts, dish, owned, hold_pieces
):
    signed_in()
    hold_pieces(dish, 68, HoldKind.OUT)
    hold_pieces(dish, 1, HoldKind.BROKEN)

    refused = counts(way="out", pieces="92")

    assert refused.status_code == 422
    assert "In the godown now: 91. You cannot take out more." in refused.text
    assert owned() == 160
    said = words(client.get(address("count", dish, uuid.uuid7())).text)
    assert "In the godown now: 91. Out at events: 68. Missing or broken: 1." in said
    assert "The 1 broken piece leaves the stock with its final bill." in said


def test_stock_10_while_the_pieces_are_typed_the_page_shows_what_the_change_would_do(
    client, signed_in, dish, hold_pieces
):
    signed_in()
    loading = timezone.now() + timedelta(days=9)
    hold_pieces(dish, 150, HoldKind.BOOKED, starts=loading)
    day = date_format(timezone.localdate(loading), "D j M")

    def look(**typed):
        return words(client.get(address("count", dish, uuid.uuid7()), typed, headers=IN_A_BOX).text)

    assert "After saving 180 From today, every day has 20 more. Add 20 pieces" in look(
        way="in", pieces="20"
    )
    short = look(way="out", pieces="20")
    assert f"After saving 140 Then {day} is 10 short." in short
    assert short.endswith("Home shows it in red on that event. Take out 20 pieces")
    assert "Only 160 are in the godown now, so only 160 can be taken out." in look(
        way="out", pieces="161"
    )
    # What is no number yet says nothing.
    assert look(way="out", pieces="2o").endswith("After saving 160 Save the change")


def test_stock_10_a_save_that_leaves_a_booking_short_warns_first_and_then_saves(
    signed_in, counts, dish, owned, hold_pieces
):
    signed_in()
    hold_pieces(dish, 150, HoldKind.BOOKED)
    key = uuid.uuid7()

    # A quick tap, before the page could show the warning.
    stopped = counts(key, way="out", pieces="20", note="Bent", headers=IN_A_BOX)

    assert (stopped.status_code, owned()) == (422, 160)
    assert "is 10 short." in stopped.text
    boxes = boxes_of(stopped.text, "change-count")
    assert (boxes["pieces"], boxes["note"], boxes["warned"]) == ("20", "Bent", "20")
    # The warning is about 20 pieces. Another number has its own.
    assert counts(key, **{**boxes, "pieces": "21"}).status_code == 422
    counts(key, **boxes)
    assert owned() == 140


def test_stock_7_the_same_form_sent_twice_counts_once_and_both_answers_say_so(
    signed_in, counts, owned
):
    signed_in()
    key = uuid.uuid7()

    answers = [counts(key, note="From the new shop"), counts(key, note="From  the new shop ")]

    assert owned() == 180
    assert {answer.url for answer in answers} == {answers[0].url}
    assert notices(answers[1])[-1] == "Saved. Chafing dish, steel: 180 pieces in stock now."


@pytest.mark.parametrize(
    "typed", [{"pieces": "21"}, {"why_in": "found"}, {"way": "out"}, {"note": "Another"}]
)
def test_a_used_count_form_says_nothing_new_was_saved(
    client, signed_in, counts, dish, owned, typed
):
    signed_in()
    key = uuid.uuid7()
    counts(key)

    response = counts(key, **typed)

    assert owned() == 180
    assert "Nothing new was saved: this form was used already." in notices(response)[-1]
    assert client.get(address("count", dish, key)).url == address("item", dish)
    # A look that comes late never brings the item's box into the look's place.
    late = client.get(
        address("count", dish, key), {"way": "in", "pieces": "20"}, headers=IN_A_BOX
    ).text
    assert "Where the pieces are" not in late
