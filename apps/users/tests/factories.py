"""Test data for users (factory-boy, ADR-0015).

Like the real ones: a person of a business has no password and their key as their
username (SIGN-2), and only an Owner has an email (SIGN-3).
"""

import uuid

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory, Password

from apps.businesses.tests.factories import BranchRecordFactory
from apps.users.models import CodeKind, Membership, Role, SignInCode, User
from apps.users.selectors import CODE_TIME
from apps.users.services import code_hash

#: The password of every developer that DeveloperFactory makes.
PASSWORD = "test-password"


class UserFactory(DjangoModelFactory):
    """A person with no password and no email, in no business yet."""

    class Meta:
        model = User

    id = factory.LazyFunction(uuid.uuid7)
    username = factory.LazyAttribute(lambda user: user.id.hex)
    first_name = factory.Sequence(lambda n: f"Person {n}")
    # No password: Django keeps one that nothing matches.
    password = Password(None)


class DeveloperFactory(UserFactory):
    """The developer, who signs in at the Django admin's page with a password (SIGN-34)."""

    username = factory.Sequence(lambda n: f"developer{n}")
    first_name = ""
    is_staff = True
    password = Password(PASSWORD)


class MembershipFactory(BranchRecordFactory):
    """A person in a business, with the role of the least access unless a test asks for
    another. MembershipFactory(owner=True) makes an Owner, with an email.
    """

    class Meta:
        model = Membership

    class Params:
        owner = factory.Trait(
            role=Role.OWNER,
            user=factory.SubFactory(
                UserFactory, email=factory.LazyAttribute(lambda u: f"{u.username}@example.com")
            ),
        )

    user = factory.SubFactory(UserFactory)
    role = Role.GODOWN_MANAGER


class SignInCodeFactory(DjangoModelFactory):
    """A code from an Owner for a new Godown Manager. A test gives the plain code as `code`."""

    class Meta:
        model = SignInCode
        exclude = ["code"]

    code = "BCDFGHJK"
    user = factory.LazyFunction(lambda: MembershipFactory().user)
    kind = CodeKind.FROM_OWNER
    made_by = factory.LazyFunction(lambda: MembershipFactory(owner=True).user)
    code_hash = factory.LazyAttribute(lambda made: code_hash(made.code))
    created_at = factory.LazyFunction(timezone.now)
    ends_at = factory.LazyAttribute(lambda made: made.created_at + CODE_TIME)
