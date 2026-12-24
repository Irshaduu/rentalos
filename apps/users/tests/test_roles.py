"""Roles: what each may do is one list in the code, asked through Django's has_perm
(ADR-0020). Every page is asked once for every kind of visitor in tests/test_permissions.py."""

import re
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, Permission
from django.template import engines

from apps.users.models import Role, User
from apps.users.roles import PERMISSIONS, add_permissions
from apps.users.tests.factories import DeveloperFactory, MembershipFactory, UserFactory

APPS = Path(settings.BASE_DIR) / "apps"

#: Who has each permission of this app, typed by hand: the second opinion on permissions.py.
USERS_PERMISSIONS = {
    "users.sign_in_by_email": {Role.OWNER},
    "users.manage_users": {Role.OWNER},
    "users.make_sign_in_code": {Role.OWNER},
    "users.edit_business_details": {Role.OWNER},
}


@pytest.fixture
def see_money(monkeypatch):
    """A permission for these tests only: the Owner and the Accountant have it."""
    monkeypatch.setitem(PERMISSIONS, "tests.see_money", frozenset({Role.OWNER, Role.ACCOUNTANT}))
    return "tests.see_money"


def person(role):
    """A user as each request loads them: with nothing remembered."""
    return User.objects.get(pk=MembershipFactory(role=role).user_id)


@pytest.mark.django_db
@pytest.mark.parametrize("role", [Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF])
def test_role_7_a_member_has_what_the_list_gives_their_role(see_money, role):
    assert person(role).has_perm(see_money) is (role != Role.OFFICE_STAFF)


@pytest.mark.django_db
@pytest.mark.parametrize("role", Role.values)
def test_role_38_role_41_and_role_47_the_users_permissions_go_to_the_owner_only(role):
    user = person(role)

    has = {name for name in PERMISSIONS if name.startswith("users.") and user.has_perm(name)}

    assert has == {name for name, roles in USERS_PERMISSIONS.items() if role in roles}


def test_role_4_every_permission_names_the_owner():
    assert PERMISSIONS
    assert [name for name, roles in PERMISSIONS.items() if Role.OWNER not in roles] == []


@pytest.mark.django_db
def test_role_5_a_permission_nobody_listed_is_a_no(see_money):
    assert not person(Role.OWNER).has_perm("tests.see_everything")


@pytest.mark.django_db
@pytest.mark.parametrize(("role", "shown"), [(Role.ACCOUNTANT, "yes"), (Role.GODOWN_MANAGER, "no")])
def test_role_6_a_template_asks_the_same_list(see_money, rf, role, shown):
    page = "{% if perms.tests.see_money %}yes{% else %}no{% endif %}"
    request = rf.get("/")
    request.user = person(role)

    assert engines["django"].from_string(page).render({}, request) == shown


@pytest.mark.django_db
def test_djangos_async_check_reads_the_same_list(see_money):
    accountant = person(Role.ACCOUNTANT)
    accountant.has_perm(see_money)  # reads the membership here, in the test's own thread

    assert async_to_sync(accountant.ahas_perm)(see_money)


@pytest.mark.django_db
def test_nobody_outside_a_business_has_a_permission(see_money):
    turned_off = MembershipFactory(owner=True, is_active=False).user
    turned_off_in_the_admin = MembershipFactory(owner=True, user__is_active=False).user

    for user in [turned_off, turned_off_in_the_admin, UserFactory(), AnonymousUser()]:
        assert not user.has_perm(see_money)
        assert user.get_all_permissions() == set()


@pytest.mark.django_db
def test_the_developer_and_a_member_never_share_permissions(see_money):
    of_the_admin = Permission.objects.get(codename="view_user")
    developer = DeveloperFactory()
    developer.user_permissions.add(of_the_admin)
    owner = MembershipFactory(owner=True).user
    owner.user_permissions.add(of_the_admin)

    assert developer.has_perm("users.view_user")
    assert not developer.has_perm(see_money)
    assert owner.has_perm(see_money)
    assert not owner.has_perm("users.view_user")


@pytest.mark.django_db
def test_asking_twenty_times_costs_one_query(see_money, django_assert_num_queries):
    accountant = person(Role.ACCOUNTANT)

    with django_assert_num_queries(1):
        for _ in range(20):
            accountant.has_perm(see_money)


def test_a_permission_never_starts_with_one_of_djangos_own_words():
    with pytest.raises(ValueError, match="Django's own words"):
        add_permissions("tests", {"change_rent": {Role.OWNER}})


def test_a_permission_names_at_least_one_role_and_only_known_ones():
    with pytest.raises(ValueError, match="No role"):
        add_permissions("tests", {"see_bills": set()})
    with pytest.raises(ValueError, match="site_manager"):
        add_permissions("tests", {"see_bills": {"site_manager"}})


# ---------------------------------------------------------------------------
# Scans of the code: a role checked by its name works today, and no other test sees it.

#: A role compared in Python or in a template: Role.OWNER, role == "owner", role in [...].
ROLE_CHECK = re.compile(
    r"\bRole\.[A-Z]|\brole\s*[!=]=|[\"']\s*[!=]=\s*(\w+\.)*role\b"
    r"|\brole\s+(not\s+)?in\s*[\[({]|\.role\s+(not\s+)?in\b|\bis_owner\b"
)

#: A shortcut for every role, which would give a role added later the permission too.
EVERY_ROLE = re.compile(r"\bRole\.(values|choices|names|labels)\b|\(\s*Role\s*\)|\bin\s+Role\b")


def lines_with(pattern, files):
    return [
        f"{path.relative_to(settings.BASE_DIR)}:{number}: {line.strip()}"
        for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]


def test_role_6_no_page_checks_a_role_by_its_name():
    files = [
        *APPS.glob("*/*views.py"),
        *APPS.glob("*/*forms.py"),
        # These two also decide what a page shows.
        *APPS.glob("*/selectors.py"),
        *APPS.glob("*/templatetags/*.py"),
        *APPS.glob("*/templates/**/*.html"),
        *(Path(settings.BASE_DIR) / "templates").glob("**/*.html"),
    ]
    # A floor, so a scan that read nothing cannot pass for clean.
    assert {"views.py", "forms.py", "selectors.py", "menu.py"} <= {path.name for path in files}

    found = lines_with(ROLE_CHECK, files)

    assert not found, "Ask a permission (has_perm, perms) instead:\n" + "\n".join(found)


def test_role_5_a_permission_list_names_each_role_one_by_one():
    files = list(APPS.glob("*/permissions.py"))
    assert files

    found = lines_with(EVERY_ROLE, files)

    assert not found, "Name each role, so a role added later starts with none:\n" + "\n".join(found)


@pytest.mark.parametrize(
    "line",
    [
        "if request.membership.role == Role.OWNER:",
        'if role == "owner":',
        "if 'owner' == membership.role:",
        '{% if request.membership.role != "accountant" %}',
        "if membership.role in OFFICE_ROLES:",
        'if role not in ["owner"]:',
        "{% if user.is_owner %}",
    ],
)
def test_role_6_a_role_checked_by_its_name_is_caught(line):
    assert ROLE_CHECK.search(line)


@pytest.mark.parametrize(
    "line",
    [
        'if request.user.has_perm("users.manage_users"):',
        "{% if perms.users.manage_users %}",
        '<ul role="list">',
        "{{ request.membership.get_role_display }}",
        'role = forms.ChoiceField(label=_("Role"))',
        "Not open to your role in this business.",
    ],
)
def test_role_6_a_permission_or_a_plain_word_passes(line):
    assert not ROLE_CHECK.search(line)


@pytest.mark.parametrize("line", ["set(Role)", "set(Role.values)", "{role for role in Role}"])
def test_role_5_a_shortcut_for_every_role_is_caught(line):
    assert EVERY_ROLE.search(line)
