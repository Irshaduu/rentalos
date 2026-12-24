"""Each role's menu, written once, beside the roles (ADR-0020; docs/SCREENS.md, Each role's menu).

A row names its page by the page's address name, as text, so `users` never imports an app above
it. A row shows only when that page's own mark lets the person in, through the same check as the
page (ROLE-8). So a row joins its lists in the same pull request as its page, at its place in
docs/SCREENS.md; reverse() fails on a page that does not exist.
"""

from dataclasses import dataclass, replace

from django.urls import resolve, reverse
from django.utils.translation import gettext_lazy as _

from apps.users.models import Role
from apps.users.selectors import may_open

#: A phone shows at most this many tabs.
TABS = 5


@dataclass(frozen=True)
class Row:
    """One row of a menu: its page's address name, like "stock:stock", its word and its icon.
    `also` is the pages of the same section that stand under an address of their own."""

    page: str
    word: str
    icon: str
    also: tuple[str, ...] = ()


# A day and an event of its calendar stand under an address of their own.
HOME = Row("home:home", _("Home"), "house", also=("home:day",))
AVAILABILITY = Row("home:availability", _("Availability"), "calendar-days")
# The customers are reached from it (docs/SCREENS.md).
BOOKINGS = Row("bookings:bookings", _("Bookings"), "clipboard-list", also=("bookings:customers",))
ACCOUNTS = Row("bills:accounts", _("Accounts"), "indian-rupee")
GODOWN = Row("godown:godown", _("Godown"), "truck")
STOCK = Row("stock:stock", _("Stock"), "package")
OVERVIEW = Row("home:overview", _("Overview"), "chart-no-axes-column")

#: The sections of each role, in their order.
SECTIONS: dict[str, list[Row]] = {
    Role.OWNER: [HOME, AVAILABILITY, BOOKINGS, ACCOUNTS, GODOWN, STOCK, OVERVIEW],
    Role.ACCOUNTANT: [HOME, ACCOUNTS, BOOKINGS, STOCK],
    Role.OFFICE_STAFF: [HOME, AVAILABILITY, BOOKINGS, STOCK],
    # This role comes to a booking from its loads, and has no list of the bookings.
    Role.GODOWN_MANAGER: [
        HOME,
        replace(GODOWN, also=("bookings:bookings",)),
        AVAILABILITY,
        STOCK,
    ],
}

#: What a tap on the person's name opens, the same list for every role.
ACCOUNT = [
    Row("users:users", _("Users"), "users"),
    Row("users:business_details", _("Business details"), "file-text"),
    Row("users:sign_out", _("Sign out"), "log-out"),
]


@dataclass(frozen=True)
class ShownRow:
    """A row on the page: its address, and whether the open page is in its section."""

    address: str
    word: str
    icon: str
    lit: bool


@dataclass(frozen=True)
class Menu:
    """The menu of one person: every section, the phone's tabs with what is under More, and the
    account's rows."""

    rows: list[ShownRow]
    account: list[ShownRow]

    @property
    def tabs(self):
        return self.rows if len(self.rows) <= TABS else self.rows[: TABS - 1]

    @property
    def more(self):
        return self.rows[len(self.tabs) :]


def menu_of(request):
    """The menu of the person who asks for this page. It costs no query."""
    return Menu(
        rows=_shown(SECTIONS[request.membership.role], request),
        account=_shown(ACCOUNT, request),
    )


def _shown(rows, request):
    """The rows whose page lets this person in, with the one of the open page lit."""
    shown = []
    for row in rows:
        address = reverse(row.page)
        if may_open(request.user, resolve(address).func):
            section = [address, *map(reverse, row.also)]
            lit = any(_is_open(one, request.path) for one in section)
            shown.append(ShownRow(address, row.word, row.icon, lit))
    return shown


def _is_open(address, path):
    """Whether the open page is this one or one under it: /users/new/ is under /users/. Every
    address is under Home's, so that one is only itself."""
    return path == address or (address != "/" and path.startswith(address))
