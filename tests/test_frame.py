"""Every page of the app sits in one frame (templates/app.html), and the frame says which page is
open. It finds the pages by itself, from the permission matrix, so a new page needs no new line.
"""

import re

import pytest
from test_permissions import ACCOUNTANT, GODOWN, MATRIX, OFFICE, OWNER, PAGES, PICTURES, address_of

from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

ROLES = [OWNER, ACCOUNTANT, OFFICE, GODOWN]

#: Pages that open with no frame, and why.
NO_FRAME = {"users:sign_out": "one card with two buttons, which asks a question"} | dict.fromkeys(
    PICTURES, "a picture, which a page shows"
)


#: Pages that a role may open and has no row for, and why. Nothing is lit there.
NO_ROW = dict.fromkeys(
    [("bookings:booking", GODOWN), ("bookings:map_link", GODOWN)],
    "the Godown Manager comes to a booking from an item, and later from Home and the Godown",
)


def framed_pages():
    """Each page with the frame, with each role that may open it."""
    return [
        (name, role)
        for name in sorted(MATRIX.keys() - NO_FRAME.keys())
        for role in ROLES
        if MATRIX[name][role] == 200
    ]


def part(html, tag, name):
    """One part of the page, from its start tag to its end: it holds no other of its kind."""
    begin = html.index(f'<{tag} class="{name}"')
    return html[begin : html.index(f"</{tag}>", begin)]


def lit(html):
    return html.count('aria-current="page"')


def test_what_has_no_frame_names_real_pages():
    assert NO_FRAME.keys() <= PAGES.keys()
    assert NO_ROW.keys() <= set(framed_pages())


@pytest.mark.django_db
@pytest.mark.parametrize(("name", "role"), framed_pages())
def test_role_8_every_page_stands_in_the_frame_and_lights_its_own_row(client, name, role):
    member = MembershipFactory(role=Role(role))
    client.force_login(member.user)

    html = client.get(address_of(name, member.business)).text

    # The sidebar and the phone's top bar each hold the account, and app.css shows one of them.
    assert html.count('<details class="account') == 2
    assert html.count('<main class="main"') == 1
    assert html.count('id="not-sent"') == 1
    assert member.user.shown_name() in part(html, "aside", "sidebar")
    has_a_row = (name, role) not in NO_ROW
    assert lit(part(html, "aside", "sidebar")) == has_a_row
    # The account's own pages have no tab.
    assert lit(part(html, "nav", "tabbar")) == (has_a_row and not name.startswith("users:"))


@pytest.mark.django_db
def test_a_page_of_the_app_says_not_saved_when_a_send_did_not_go(client):
    client.force_login(MembershipFactory().user)

    html = client.get("/stock/").text
    notice = html[html.index('id="not-sent"') :]

    assert re.search(r'data-silent-saving="Not saved: no internet', notice)
    assert re.search(r'data-broken-saving="Not saved: something went wrong on our side', notice)
    assert 'data-refused-saving="Not saved.' in notice
    # Its save may have gone through, so this one never says that it did not.
    assert "Not saved" not in notice.split('data-lost-saving="')[1].split('"')[0]
