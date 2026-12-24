"""Each request finds its business, every page is guarded by its mark, and a session lasts
30 days (apps/users/middleware.py and decorators.py)."""

from datetime import timedelta

import pytest
from django.contrib import admin
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import path
from django.utils import timezone

from apps.users.decorators import page
from apps.users.models import Membership, Role
from apps.users.roles import PERMISSIONS
from apps.users.services import turn_off, turn_on
from apps.users.tests.factories import DeveloperFactory, MembershipFactory, UserFactory


@page(every_member=True)
def every_members_page(request):
    return HttpResponse(
        f"{request.business.name}, {request.branch.name}, {request.membership.role}"
    )


@page("tests.see_money")
def money_page(request):
    return HttpResponse("money")


@page("tests.no_such_permission")
def unknown_permission_page(request):
    return HttpResponse("nobody should see this")


def page_with_no_mark(request):
    return HttpResponse("nobody should see this")


# Public: it tests that such a page needs no business, and what a visitor is told.
@login_not_required
def public_page(request):
    return HttpResponse(" ".join([str(request.business), *map(str, get_messages(request))]))


# Public: it keeps something for a visitor, as the sign-in page does.
@login_not_required
def typed_page(request):
    request.session["typed"] = "something"
    return HttpResponse("kept")


urlpatterns = [
    path("typed/", typed_page),
    path("everyone/", every_members_page),
    path("money/", money_page),
    path("unknown/", unknown_permission_page),
    path("no-mark/", page_with_no_mark),
    path("public/", public_page),
    path("admin/", admin.site.urls),
]

pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]

NOT_SAVED = "your last change was not saved"


@pytest.fixture(autouse=True)
def see_money(monkeypatch):
    """A permission for these tests only: the Owner and the Accountant have it."""
    monkeypatch.setitem(PERMISSIONS, "tests.see_money", frozenset({Role.OWNER, Role.ACCOUNTANT}))


@pytest.fixture
def owner():
    return MembershipFactory(owner=True)


def signed_in(user):
    """A browser of its own, signed in as this user."""
    client = Client()
    client.force_login(user)
    return client


def test_a_page_gets_its_business_its_branch_and_the_membership(client):
    member = MembershipFactory()
    client.force_login(member.user)

    said = client.get("/everyone/").text

    assert said == f"{member.business.name}, {member.branch.name}, godown_manager"


@pytest.mark.parametrize(
    ("role", "answer"), [(Role.OWNER, 200), (Role.ACCOUNTANT, 200), (Role.OFFICE_STAFF, 403)]
)
def test_role_10_a_page_opens_only_for_the_roles_with_its_permission(client, role, answer):
    client.force_login(MembershipFactory(role=role).user)

    response = client.get("/money/")

    assert response.status_code == answer
    assert ("money" in response.text) is (answer == 200)
    assert ("Not open to your role" in response.text) is (answer == 403)


@pytest.mark.parametrize("address", ["/no-mark/", "/unknown/"])
def test_a_page_with_no_mark_or_an_unknown_permission_is_refused_to_everyone(
    client, owner, address
):
    client.force_login(owner.user)

    assert client.get(address).status_code == 403


@pytest.mark.parametrize("more", [{}, {"is_superuser": True}])
def test_sign_34_the_developer_is_refused_every_page_of_a_business(client, more):
    # A superuser has every permission, so the membership is asked first.
    client.force_login(DeveloperFactory(**more))

    for address in ["/everyone/", "/money/"]:
        assert client.get(address).status_code == 403


def test_a_public_page_and_the_admin_need_no_business(client):
    assert client.get("/public/").text == "None"

    client.force_login(DeveloperFactory(is_superuser=True))
    assert client.get("/admin/").status_code == 200


@pytest.mark.parametrize("address", ["/admin/", "/admin/users/user/"])
def test_sign_34_a_visitor_to_the_admin_goes_to_its_own_sign_in_page(client, address):
    # The business's sign-in page never takes a password.
    assert client.get(address).url == f"/admin/login/?next={address}"


def test_a_refused_page_is_never_kept_by_the_browser(client):
    client.force_login(MembershipFactory().user)

    response = client.get("/money/")

    assert response.status_code == 403
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize(
    "wrong", [{}, {"permission": "tests.see_money", "every_member": True}], ids=["none", "both"]
)
def test_a_mark_names_one_permission_or_says_every_member(wrong):
    with pytest.raises(TypeError, match="names one permission"):
        page(**wrong)


def test_a_page_costs_one_query_for_its_business(client, django_assert_num_queries):
    client.force_login(MembershipFactory(last_here_at=timezone.now()).user)

    # The session, the user, then the membership with its business and branch. Then the
    # session is saved again, to start its 30 days again: one update, inside a savepoint
    # and its release.
    with django_assert_num_queries(6):
        client.get("/everyone/")


# ---------------------------------------------------------------------------
# Sessions


def test_sign_25_a_session_lasts_until_30_days_after_the_last_visit(client, settings):
    client.force_login(MembershipFactory().user)
    # The last visit was 29 days ago.
    Session.objects.update(expire_date=timezone.now() + timedelta(days=1))

    response = client.get("/everyone/")

    # The browser keeps its cookie when it closes, and each visit starts the time again.
    assert response.cookies[settings.SESSION_COOKIE_NAME]["max-age"] == 30 * 24 * 60 * 60
    ends = Session.objects.get().expire_date
    assert timedelta(days=29, hours=23) < ends - timezone.now() <= timedelta(days=30)


def test_sign_41_the_session_of_a_visitor_ends_after_a_day(client, settings):
    response = client.get("/typed/")

    assert response.cookies[settings.SESSION_COOKIE_NAME]["max-age"] == 24 * 60 * 60
    ends = Session.objects.get().expire_date
    assert timedelta(hours=23) < ends - timezone.now() <= timedelta(days=1)


def test_sign_25_a_visitors_session_lasts_30_days_from_the_moment_they_sign_in(client, settings):
    client.get("/typed/")
    request = RequestFactory().post("/")
    request.session = client.session

    login(request, MembershipFactory().user)
    request.session.save()

    ends = Session.objects.get().expire_date
    assert ends - timezone.now() > timedelta(days=29, hours=23)


#: Cookies that Django itself never makes, written as a browser sends them.
ODD_KEYS = {
    "a NUL": '"aaaaaaaa\\000"',
    "a line break": '"aaaaaaaa\\012b"',
    "no letter at all": '"aaaaaaaa\\355\\240\\200"',
    "capitals": "A" * 32,
    "far too long": "a" * 5000,
}


@pytest.mark.parametrize("cookie", ODD_KEYS.values(), ids=ODD_KEYS)
@pytest.mark.parametrize("address", ["/public/", "/everyone/", "/nowhere/", "/admin/"])
def test_a_session_key_that_cannot_be_is_no_session(client, settings, address, cookie):
    """PostgreSQL takes no text with a NUL, so asking it for that key broke every page."""
    settings.DEBUG = False
    usual = client.get(address)

    odd = client.get(address, headers={"Cookie": f"{settings.SESSION_COOKIE_NAME}={cookie}"})

    assert (odd.status_code, odd.get("Location")) == (usual.status_code, usual.get("Location"))


def test_sign_28_a_visitor_goes_to_sign_in_and_back_to_the_page_after_it(client, settings):
    response = client.get("/everyone/?day=2026-12-24")

    assert response.status_code == 302
    assert response.url == f"{settings.LOGIN_URL}?next=/everyone/%3Fday%3D2026-12-24"
    # Nothing was being saved, so nothing is said.
    assert NOT_SAVED not in client.get("/public/").text


def test_sign_28_a_visitor_who_was_saving_is_told_it_was_not_saved(client, settings):
    response = client.post("/everyone/")

    assert response.url.startswith(settings.LOGIN_URL)
    assert NOT_SAVED in client.get("/public/").text


@pytest.mark.parametrize(
    ("page", "back_to"),
    [
        ("http://testserver/bookings/?month=2026-12", "/bookings/%3Fmonth%3D2026-12"),
        ("https://elsewhere.example/bookings/", "/"),
        (None, "/"),
    ],
)
def test_sign_28_a_download_leads_back_to_its_page_never_to_the_file(client, page, back_to):
    """A file that is only saved leaves the sign-in page standing there, as if the code failed."""
    headers = {"Referer": page} if page else {}

    response = client.get("/everyone/?download", headers=headers)

    assert response.url == f"/sign-in/?next={back_to}"


FROM_A_PAGE = {
    "HX-Request": "true",
    "HX-Current-URL": "http://testserver/users/?q=anjali",
}


def test_sign_29_an_ask_from_inside_a_page_sends_the_whole_page_to_sign_in(client):
    response = client.get("/everyone/", headers=FROM_A_PAGE)

    # Never a part of the page, and back to the page the person was on, not to the part.
    assert response.status_code == 204
    assert response["HX-Redirect"] == "/sign-in/?next=/users/%3Fq%3Danjali"
    assert response.content == b""


def test_sign_29_a_save_from_inside_a_page_is_told_it_was_not_saved(client):
    client.post("/everyone/", headers=FROM_A_PAGE)

    assert NOT_SAVED in client.get("/public/").text


@pytest.mark.parametrize("page", ["https://elsewhere.example/users/", "", "javascript:alert(1)"])
def test_sign_29_a_page_that_is_not_ours_leads_back_to_the_start_page(client, page):
    headers = {"HX-Request": "true", "HX-Current-URL": page}

    assert client.get("/everyone/", headers=headers)["HX-Redirect"] == "/sign-in/?next=/"


def test_sign_33_a_person_who_is_turned_off_is_signed_out_on_every_device(owner, settings):
    person = MembershipFactory(business=owner.business)
    phone, tablet = signed_in(person.user), signed_in(person.user)
    assert phone.get("/everyone/").status_code == 200

    turn_off(owner.business, person.pk, by=owner.user)

    for device in [phone, tablet]:
        assert device.get("/everyone/").url.startswith(settings.LOGIN_URL)
        assert "_auth_user_id" not in device.session


def test_sign_38_a_person_turned_on_again_needs_a_new_code_on_every_device(owner, settings):
    # This device was not used while the person was off, so no request signed it out.
    person = MembershipFactory(business=owner.business)
    phone = signed_in(person.user)

    turn_off(owner.business, person.pk, by=owner.user)
    turn_on(owner.business, person.pk, by=owner.user)

    assert phone.get("/everyone/").url.startswith(settings.LOGIN_URL)


@pytest.mark.parametrize("method", ["get", "post"])
def test_sign_33_a_session_left_over_after_turning_off_ends_at_its_next_request(settings, method):
    # turn_off() ends every session by itself. This is the second guard, for a membership
    # that was turned off any other way.
    person = MembershipFactory()
    phone = signed_in(person.user)
    Membership.objects.filter(pk=person.pk).update(is_active=False)

    response = getattr(phone, method)("/everyone/")

    assert response.url.startswith(settings.LOGIN_URL)
    assert "_auth_user_id" not in phone.session
    assert (NOT_SAVED in phone.get("/public/").text) is (method == "post")


def test_a_user_with_no_membership_is_signed_out(client, settings):
    client.force_login(UserFactory())

    assert client.get("/everyone/").url.startswith(settings.LOGIN_URL)


def test_sign_39_opening_a_page_says_the_person_is_here(client):
    member = MembershipFactory()
    assert member.last_here_at is None
    client.force_login(member.user)

    client.get("/everyone/")

    member.refresh_from_db()
    assert timezone.now() - member.last_here_at < timedelta(minutes=1)
