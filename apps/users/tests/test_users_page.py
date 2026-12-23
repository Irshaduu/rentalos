"""The Users screen (docs/SCREENS.md; docs/rules/sign-in.md, docs/rules/roles.md).

The rules of adding, changing, turning off and the codes are tested at the services
(test_users.py and test_owner_codes.py). Here: the pages, with htmx and without.
"""

import re
import uuid
from datetime import datetime, timedelta

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone

from apps.users.models import Membership, Role, SignInCode
from apps.users.selectors import people_of
from apps.users.services import turn_off
from apps.users.templatetags.people import last_here
from apps.users.tests.factories import MembershipFactory

LIST = "/users/"
IN_A_BOX = {"HX-Request": "true"}

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(client):
    member = MembershipFactory(owner=True, user__first_name="Ramesh")
    client.force_login(member.user)
    return member


@pytest.fixture
def anjali(owner):
    return MembershipFactory(
        business=owner.business, role=Role.OFFICE_STAFF, user__first_name="Anjali"
    )


def address(name, person, *more):
    return reverse(f"users:{name}", args=[person.pk, *more])


def notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def adds(client, key=None, headers=None, **typed):
    typed = {"name": "Divya", "role": "godown_manager", "email": "", **typed}
    where = reverse("users:new", args=[key or uuid.uuid7()])
    return client.post(where, typed, headers=headers)


# ---------------------------------------------------------------------------
# The list


def test_sign_39_the_list_says_who_was_here_and_who_never_came(client, owner, anjali):
    html = client.get(LIST).text

    assert re.search(r"Anjali.*?Office Staff.*?Not signed in yet", html, re.S)
    assert re.search(r"Ramesh.*?Owner.*?Now", html, re.S)


def test_a_person_who_is_turned_off_stands_apart(client, owner, anjali):
    assert "Turned off" not in client.get(LIST).text

    turn_off(owner.business, anjali.pk, by=owner.user)

    turned_off = client.get(LIST).text.split('id="turned-off"')[1]
    assert "Anjali" in turned_off
    assert "Ramesh" not in turned_off


@pytest.mark.parametrize(
    ("before", "words"),
    [
        ({}, "Now"),
        ({"minutes": 4}, "Now"),
        ({"minutes": 6}, "Today, 9:14 AM"),
        ({"hours": 10}, "Yesterday, 11:20 PM"),
        ({"days": 42}, "12 Nov 2026"),
    ],
)
def test_sign_39_when_a_person_was_last_here_in_words(monkeypatch, before, words):
    now = datetime(2026, 12, 24, 9, 20, tzinfo=timezone.get_default_timezone())
    monkeypatch.setattr(timezone, "now", lambda: now)

    assert last_here(Membership(last_here_at=now - timedelta(**before))) == words


def test_sign_39_a_person_who_never_signed_in_says_so():
    assert last_here(Membership()) == "Not signed in yet"


# ---------------------------------------------------------------------------
# Adding a person


def test_sign_37_an_owner_adds_a_person_and_lands_where_their_code_is_made(client, owner):
    key = uuid.uuid7()

    response = adds(client, key)

    person = people_of(owner.business).get(pk=key)
    assert (person.user.first_name, person.role) == ("Divya", Role.GODOWN_MANAGER)
    assert response.url == address("user", person)
    assert notices(response) == ["Divya is added."]
    assert "Make a sign-in code" in client.get(response.url).text


def test_sign_37_a_new_owner_needs_an_email_and_the_box_says_so(client, owner):
    refused = adds(client, role="owner")

    assert refused.status_code == 422
    assert "An Owner needs an email" in refused.text
    # What was typed stays.
    assert 'value="Divya"' in refused.text

    adds(client, role="owner", email="divya@example.com")
    assert people_of(owner.business).filter(user__email="divya@example.com").exists()


def test_an_email_half_typed_for_another_role_is_never_refused(client, owner):
    # The page hides the email's box for this role, so nobody would see why.
    key = uuid.uuid7()

    response = adds(client, key, role="office_staff", email="half@")

    assert response.url == reverse("users:user", args=[key])
    assert people_of(owner.business).get(pk=key).user.email == ""


def test_an_owners_email_half_typed_is_refused_beside_its_box(client, owner):
    refused = adds(client, role="owner", email="half@")

    assert refused.status_code == 422
    assert "Type the whole email, like name@example.com." in refused.text


def test_an_email_of_another_user_is_refused_in_words(client, owner):
    refused = adds(client, role="owner", email=owner.user.email.upper())

    assert refused.status_code == 422
    assert "Another user already has this email." in refused.text


def test_a_name_and_a_role_are_needed(client, owner):
    refused = adds(client, name=" ", role="")

    assert "Type the person" in refused.text
    assert "Pick a role." in refused.text
    assert people_of(owner.business).count() == 1


def test_a_form_sent_twice_adds_one_person_and_both_answers_say_so(client, owner):
    key = uuid.uuid7()

    answers = [adds(client, key), adds(client, key)]

    assert people_of(owner.business).count() == 2
    assert {response.url for response in answers} == {reverse("users:user", args=[key])}


def test_a_form_brought_back_and_filled_in_for_someone_else_says_nothing_new_was_saved(
    client, owner
):
    key = uuid.uuid7()
    adds(client, key)

    response = adds(client, key, name="Faisal")

    assert not people_of(owner.business).filter(user__first_name="Faisal").exists()
    assert "Nothing new was saved: this form already added Divya." in notices(response)[-1]


# ---------------------------------------------------------------------------
# A person's box


def test_a_box_is_only_its_part_for_htmx_and_a_page_by_its_address(client, owner, anjali):
    in_a_box = client.get(address("user", anjali), headers=IN_A_BOX).text
    page = client.get(address("user", anjali)).text

    assert "<html" not in in_a_box
    assert 'id="box-title"' in in_a_box
    assert "<html" in page
    assert in_a_box.count("<form") == page.count("<form")
    # Each page has one box to swap into, and no two things with one id.
    for html in [page, client.get(LIST).text]:
        ids = re.findall(r'\bid="([^"]+)"', html)
        assert ids.count("box") == 1
        assert len(ids) == len(set(ids))


def test_sign_40_a_person_gets_a_new_name_and_a_new_role(client, owner, anjali):
    response = client.post(address("edit", anjali), {"name": "Anjali P", "role": "accountant"})

    anjali.refresh_from_db()
    assert (anjali.user.first_name, anjali.role) == ("Anjali P", Role.ACCOUNTANT)
    assert response.url == LIST
    assert notices(response) == ["Saved: Anjali P, Accountant."]


def boxes_of(response):
    """What the form of a person's box would send back, untouched."""
    form = re.search(r'<form[^>]*id="edit-user".*?</form>', response.text, re.S).group()
    sent = {}
    for box in re.findall(r"<input[^>]*>", form):
        name = re.search(r'name="([^"]*)"', box).group(1)
        value = re.search(r'value="([^"]*)"', box)
        if 'type="radio"' not in box or "checked" in box:
            sent[name] = value.group(1) if value else ""
    return sent


def test_sign_40_two_owners_with_one_box_open_never_undo_each_others_work(client, owner, anjali):
    second = type(client)()
    second.force_login(MembershipFactory(owner=True, business=owner.business).user)
    opened = boxes_of(client.get(address("user", anjali)))

    second.post(address("edit", anjali), {**opened, "role": "godown_manager"})
    # The first Owner's page still holds the old role, and they fix only the name.
    response = client.post(address("edit", anjali), {**opened, "name": "Anjali P"})

    anjali.refresh_from_db()
    assert (anjali.user.first_name, anjali.role) == ("Anjali P", Role.GODOWN_MANAGER)
    assert notices(response) == ["Saved: Anjali P, Godown Manager."]


def test_sign_40_a_refused_box_still_knows_what_it_was_opened_with(client, owner, anjali):
    opened = boxes_of(client.get(address("user", anjali)))
    assert opened.keys() == {"csrfmiddlewaretoken", "name", "initial-name", "role", "initial-role"}

    typed = {**opened, "name": "", "role": "accountant"}
    again = boxes_of(client.post(address("edit", anjali), typed))

    assert (again["initial-name"], again["initial-role"]) == ("Anjali", "office_staff")
    assert (again["name"], again["role"]) == ("", "accountant")


def test_sign_40_nobody_becomes_an_owner_here(client, owner, anjali):
    assert 'value="owner"' not in client.get(address("user", anjali)).text

    refused = client.post(address("edit", anjali), {"name": "Anjali", "role": "owner"})

    assert refused.status_code == 422
    anjali.refresh_from_db()
    assert anjali.role == Role.OFFICE_STAFF


def test_role_9_an_owners_role_is_left_out_and_never_taken(client, owner):
    assert 'name="role"' not in client.get(address("user", owner)).text

    client.post(address("edit", owner), {"name": "Ramesh K", "role": "godown_manager"})

    owner.refresh_from_db()
    owner.user.refresh_from_db()
    assert (owner.user.first_name, owner.role) == ("Ramesh K", Role.OWNER)


def test_a_refused_box_comes_back_in_its_place_with_what_was_typed(client, owner, anjali):
    typed = {"name": "", "role": "accountant"}

    refused = client.post(address("edit", anjali), typed, headers=IN_A_BOX)

    assert refused.status_code == 422
    assert "<html" not in refused.text
    assert "Type the person" in refused.text
    assert re.search(r'value="accountant"[^>]*checked', refused.text)
    # The box with the problem takes the keyboard.
    assert re.search(r'<input[^>]*name="name"[^>]*autofocus', refused.text)


def test_a_saved_box_sends_the_whole_page_on(client, owner, anjali):
    typed = {"name": "Anjali", "role": "accountant"}

    saved = client.post(address("edit", anjali), typed, headers=IN_A_BOX)

    assert (saved.status_code, saved["HX-Redirect"]) == (204, LIST)


# ---------------------------------------------------------------------------
# Making a code


def make_code(client, person, new_key=None, headers=None):
    return client.post(address("code", person, new_key or uuid.uuid7()), headers=headers)


def code_on(response):
    found = re.search(r'id="code">([B-Z]{4}-[B-Z]{4})<', response.text)
    return found and found.group(1)


@pytest.mark.parametrize("headers", [None, IN_A_BOX])
def test_sign_15_a_code_from_the_box_signs_that_person_in(client, owner, anjali, headers):
    code = code_on(make_code(client, anjali, headers=headers))

    phone = type(client)()
    phone.post("/sign-in/", {"who": code})

    assert phone.session["_auth_user_id"] == str(anjali.user.pk)


def test_sign_15_an_owners_box_has_no_code_to_make(client, owner):
    html = client.get(address("user", owner)).text

    assert "Make a sign-in code" not in html
    assert owner.user.email in html
    response = make_code(client, owner)
    assert response.url == LIST
    assert "never with this code" in notices(response)[0]


def test_sign_18_the_code_is_shown_once_with_a_way_to_send_and_copy_it(client, owner, anjali):
    new_key = uuid.uuid7()

    first = make_code(client, anjali, new_key)

    code = code_on(first)
    ends = timezone.localtime(SignInCode.objects.get().ends_at).strftime("%I:%M %p").lstrip("0")
    message = (
        f'data-share-text="Your sign-in code is {code}. It works once, until {ends}. '
        'Type it at http://testserver/sign-in/ and never share it."'
    )
    assert first.text.count(message) == 2
    assert 'data-share="share"' in first.text
    assert 'data-share="copy"' in first.text
    assert "no-store" in first["Cache-Control"]
    # The same tap sent again, or a refresh, never shows it again, and never ends it.
    again = make_code(client, anjali, new_key)
    assert again.url == address("user", anjali)
    assert "A code for Anjali was made a moment ago" in notices(again)[0]
    assert code not in client.get(again.url).text
    assert SignInCode.objects.count() == 1


def test_sign_33_no_code_is_made_for_a_person_turned_off_meanwhile(client, owner, anjali):
    turn_off(owner.business, anjali.pk, by=owner.user)

    response = make_code(client, anjali)

    assert "turned off" in notices(response)[0]
    assert not SignInCode.objects.exists()


# ---------------------------------------------------------------------------
# Turning off and on


def test_sign_33_turn_off_asks_first_and_then_does_it(client, owner, anjali):
    assert "Turn off Anjali?" in client.get(address("turn_off", anjali)).text
    anjali.refresh_from_db()
    assert anjali.is_active

    response = client.post(address("turn_off", anjali))

    anjali.refresh_from_db()
    assert not anjali.is_active
    assert notices(response) == ["Anjali is turned off."]


def test_sign_38_nobody_turns_themselves_off(client, owner):
    assert address("turn_off", owner) not in client.get(address("user", owner)).text

    response = client.post(address("turn_off", owner))

    owner.refresh_from_db()
    assert owner.is_active
    assert notices(response) == ["You cannot turn yourself off."]


def test_sign_38_a_person_turned_on_again_needs_a_new_code(client, owner, anjali):
    turn_off(owner.business, anjali.pk, by=owner.user)
    box = client.get(address("user", anjali)).text
    assert "Turn on" in box
    assert "Make a sign-in code" not in box

    response = client.post(address("turn_on", anjali))

    anjali.refresh_from_db()
    assert anjali.is_active
    # Their own page, where the new code is made.
    assert response.url == address("user", anjali)


def test_a_name_is_shown_as_it_was_typed_never_as_html(client, owner, anjali):
    anjali.user.first_name = "<b>A & B's</b>"
    anjali.user.save()

    for name in ["user", "turn_off"]:
        html = client.get(address(name, anjali)).text
        assert "<b>A &" not in html
        assert "&lt;b&gt;A &amp; B&#x27;s&lt;/b&gt;" in html
        # Never escaped twice, which would show the signs themselves.
        assert "&amp;amp;" not in html


# ---------------------------------------------------------------------------
# ROLE-41 can move to another role with one line


def test_role_7_making_codes_can_move_to_the_accountant_alone(client, monkeypatch):
    """The matrix cannot tell the two permissions apart, because the Owner has both."""
    from apps.users.roles import PERMISSIONS

    both = frozenset({Role.OWNER, Role.ACCOUNTANT})
    monkeypatch.setitem(PERMISSIONS, "users.make_sign_in_code", both)
    accountant = MembershipFactory(role=Role.ACCOUNTANT)
    person = MembershipFactory(business=accountant.business)
    client.force_login(accountant.user)

    page, box = client.get(LIST).text, client.get(address("user", person)).text

    assert "Add a user" not in page
    assert "Make a sign-in code" in box
    assert "Save the changes" not in box
    assert address("turn_off", person) not in box
    assert code_on(make_code(client, person))
    for name in ["edit", "turn_off", "turn_on"]:
        assert client.get(address(name, person)).status_code == 403
        assert client.post(address(name, person)).status_code == 403
    new = reverse("users:new", args=[uuid.uuid7()])
    assert client.get(new).status_code == 403
    assert adds(client, role="owner", email="door@example.com").status_code == 403

    Membership.objects.filter(pk=person.pk).update(is_active=False)
    turned_off = client.get(address("user", person)).text
    assert "Turned off" in turned_off
    assert address("turn_on", person) not in turned_off
