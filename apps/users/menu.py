"""Each role's menu, written once, beside the roles (ADR-0020; docs/SCREENS.md, Each role's menu).

A row names its page by the page's address name, as text, so `users` never imports an app above
it. A row shows only when that page's own mark lets the person in, through the same check as the
page (ROLE-8). So a row joins its lists in the same pull request as its page, at its place in
docs/SCREENS.md; reverse() fails on a page that does not exist.
"""

from dataclasses import dataclass

from django.urls import resolve, reverse
from django.utils.translation import gettext_lazy as _

from apps.users.models import Role
from apps.users.selectors import may_open

#: A phone shows at most this many tabs.
TABS = 5


@dataclass(frozen=True)
class Row:
    """One row of a menu: its page's address name, like "stock:stock", its word and its icon."""

    page: str
    word: str
    icon: str


STOCK = Row("stock:stock", _("Stock"), "package")
# Until Bookings is built, which then leads here (docs/SCREENS.md).
CUSTOMERS = Row("bookings:customers", _("Customers"), "users")

#: The sections of each role, in their order.
SECTIONS: dict[str, list[Row]] = {
    Role.OWNER: [STOCK, CUSTOMERS],
    Role.ACCOUNTANT: [STOCK, CUSTOMERS],
    Role.OFFICE_STAFF: [STOCK, CUSTOMERS],
    Role.GODOWN_MANAGER: [STOCK],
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
            shown.append(ShownRow(address, row.word, row.icon, _is_open(address, request.path)))
    return shown


def _is_open(address, path):
    """Whether the open page is this one or one under it: /users/new/ is under /users/. Every
    address is under the start page's, so that one is only itself."""
    return path == address or (address != "/" and path.startswith(address))
