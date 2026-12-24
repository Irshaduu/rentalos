"""Each role's menu (apps/users/menu.py; docs/SCREENS.md, Each role's menu)."""

import re

import pytest
from django.conf import settings
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import include, path

from apps.users import menu
from apps.users.decorators import page
from apps.users.menu import Row, menu_of
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory


@page(every_member=True)
def everyones_page(request):
    return HttpResponse("ok")


@page("users.manage_users")
def owners_page(request):
    return HttpResponse("ok")


sections = [
    path(f"{name}/", everyones_page, name=name)
    for name in ["bookings", "accounts", "godown", "stock", "availability"]
]
urlpatterns = [
    path("", everyones_page, name="home"),
    path("overview/", owners_page, name="overview"),
    path("", include((sections, "planted"))),
    path("", include("apps.users.urls")),
]

HOME = Row("home", "Home", "house")
STOCK = Row("planted:stock", "Stock", "package")
OVERVIEW = Row("overview", "Overview", "info")
SEVEN = [
    HOME,
    *(Row(f"planted:{p.name}", p.name.title(), "info") for p in sections),
    OVERVIEW,
]

pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]


@pytest.fixture
def menu_at(monkeypatch):
    """The menu of a person with this role, on this page, when their sections are these."""

    def shown(role, rows, address="/"):
        monkeypatch.setitem(menu.SECTIONS, role, rows)
        request = RequestFactory().get(address)
        request.membership = MembershipFactory(role=role)
        request.user = request.membership.user
        return menu_of(request)

    return shown


def words(rows):
    return [str(row.word) for row in rows]


def lit(rows):
    return [str(row.word) for row in rows if row.lit]


def test_role_1_every_role_has_a_menu():
    assert menu.SECTIONS.keys() == set(Role)
    # The start page opens the first section, so nobody's menu is empty.
    assert all(menu.SECTIONS.values())


def test_role_8_a_row_shows_only_to_the_roles_its_page_lets_in(menu_at):
    assert words(menu_at(Role.OWNER, [HOME, OVERVIEW]).rows) == ["Home", "Overview"]
    assert words(menu_at(Role.OFFICE_STAFF, [HOME, OVERVIEW]).rows) == ["Home"]


def test_role_8_only_the_owner_has_users_under_their_name_and_everyone_sign_out(menu_at):
    assert words(menu_at(Role.OWNER, []).account) == [
        "Users",
        "Business details",
        "Sign out",
    ]
    for role in [Role.ACCOUNTANT, Role.OFFICE_STAFF, Role.GODOWN_MANAGER]:
        assert words(menu_at(role, []).account) == ["Sign out"]


def test_a_phone_shows_five_tabs_and_no_more_when_five_are_enough(menu_at):
    five = menu_at(Role.OWNER, SEVEN[:5])

    assert words(five.tabs) == words(five.rows)
    assert five.more == []


def test_a_phone_shows_four_tabs_and_the_rest_under_more(menu_at):
    seven = menu_at(Role.OWNER, SEVEN)

    assert words(seven.tabs) == ["Home", "Bookings", "Accounts", "Godown"]
    assert words(seven.more) == ["Stock", "Availability", "Overview"]
    assert len(seven.rows) == 7


def test_the_open_page_lights_its_section_and_a_page_under_it_does_too(menu_at):
    rows = [HOME, STOCK]

    assert lit(menu_at(Role.OWNER, rows, "/stock/").rows) == ["Stock"]
    assert lit(menu_at(Role.OWNER, rows, "/stock/new/").rows) == ["Stock"]
    assert lit(menu_at(Role.OWNER, rows, "/").rows) == ["Home"]
    assert lit(menu_at(Role.OWNER, rows, "/users/").account) == ["Users"]


def test_a_section_is_lit_too_by_a_page_of_it_under_another_address(menu_at):
    """As the customers are reached from Bookings, and stand under an address of their own."""
    bookings = Row("planted:bookings", "Bookings", "info", also=("planted:godown",))

    for address in ("/bookings/", "/bookings/one/", "/godown/", "/godown/one/"):
        assert lit(menu_at(Role.OWNER, [STOCK, bookings], address).rows) == ["Bookings"]
    assert lit(menu_at(Role.OWNER, [STOCK, bookings], "/stock/").rows) == ["Stock"]


def test_the_menu_costs_no_query(monkeypatch, django_assert_num_queries):
    monkeypatch.setitem(menu.SECTIONS, Role.OWNER, SEVEN)
    request = RequestFactory().get("/")
    request.membership = MembershipFactory(owner=True)
    request.user = request.membership.user
    menu_of(request)

    with django_assert_num_queries(0):
        menu_of(request)


def test_the_frame_shows_the_sections_and_puts_the_rest_under_more(client, monkeypatch):
    monkeypatch.setitem(menu.SECTIONS, Role.OWNER, [*SEVEN[1:], HOME])
    owner = MembershipFactory(owner=True)
    client.force_login(owner.user)

    html = client.get("/users/").text

    sidebar = html[html.index("<aside") : html.index("</aside>")]
    tabbar = html[html.index('<nav class="tabbar"') :]
    assert sidebar.count("nav__link") == 7
    assert tabbar.count('class="tabbar__tab"') == 4
    assert tabbar.count("menu__link") == 3


@pytest.mark.urls("config.urls")
def test_the_start_page_opens_the_first_section_of_the_menu(client, monkeypatch):
    # Until Home is built (docs/SCREENS.md). Users stands in for a section here.
    monkeypatch.setitem(menu.SECTIONS, Role.OWNER, [Row("users:users", "Users", "users")])
    client.force_login(MembershipFactory(owner=True).user)

    assert client.get("/").url == "/users/"


def test_every_icon_of_the_menu_is_in_the_sprite():
    sprite = (settings.BASE_DIR / "static/icons/icons.svg").read_text(encoding="utf-8")
    rows = [*menu.ACCOUNT, *(row for rows in menu.SECTIONS.values() for row in rows)]

    assert {row.icon for row in rows} <= set(re.findall(r'<symbol id="([a-z0-9-]+)"', sprite))
