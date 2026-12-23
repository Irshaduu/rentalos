"""The one way to sign in (ADR-0019), and to ask what a person may do (ADR-0020).

It is the only backend in AUTHENTICATION_BACKENDS, so every way in comes through it.
"""

from asgiref.sync import sync_to_async
from django.contrib.auth.backends import ModelBackend
from django.views.decorators.debug import sensitive_variables

from apps.users.models import User
from apps.users.roles import permissions_of
from apps.users.selectors import is_locked, membership_of, user_by_username
from apps.users.services import (
    check_email_code,
    check_letter_code,
    clear_wrong_passwords,
    count_wrong_password,
)


class SignInBackend(ModelBackend):
    """Django's own backend, with its sign-in check and its permissions replaced.

    Three ways in: an Owner's code by email, a code of 8 letters (from an Owner for
    everyone else, or by phone for an Owner), and a username with a password for the
    developer only, at the Django admin's own page (SIGN-2, SIGN-14, SIGN-34). A backend
    only says yes or no, never why.
    """

    def get_all_permissions(self, user_obj, obj=None):
        """A member's permissions come from the list in the code, for their role.

        The developer keeps Django's own, from the database, for the admin. A member
        never gets those, and a person who is turned off has none.
        """
        if user_obj.is_active and user_obj.is_developer:
            return super().get_all_permissions(user_obj, obj)
        membership = membership_of(user_obj)
        return permissions_of(membership.role) if membership and obj is None else set()

    async def aget_all_permissions(self, user_obj, obj=None):
        return await sync_to_async(self.get_all_permissions)(user_obj, obj)

    # Django masks a credential in its sign-in signals when its name holds "secret" or
    # "password", so each code's name here has one.
    @sensitive_variables()
    def authenticate(
        self,
        request,
        username=None,
        password=None,
        sign_in_code_id=None,
        email_code_secret=None,
        letter_code_secret=None,
        **kwargs,
    ):
        if letter_code_secret is not None:
            record = check_letter_code(letter_code_secret)
            return record.user if record else None
        if sign_in_code_id is not None and email_code_secret is not None:
            record = check_email_code(sign_in_code_id, email_code_secret)
            return record.user if record else None
        if username is not None and password is not None:
            return self._with_password(username, password)
        return None

    @sensitive_variables()
    async def aauthenticate(self, request, **credentials):
        # Django's async sign-in goes through the same check, never around it.
        return await sync_to_async(self.authenticate)(request, **credentials)

    @sensitive_variables()
    def _with_password(self, username, password):
        user = user_by_username(username)
        # Nobody else has a password. A locked developer is refused even with the right
        # one, and the try is not counted (SIGN-35).
        if user is None or not user.is_developer or is_locked(user):
            # The password hasher runs anyway, so the answer takes as long as a real
            # check, and never tells which usernames exist or are locked.
            User().set_password(password)
            return None
        if not user.check_password(password):
            count_wrong_password(user)
            return None
        # The lock is asked once more here, after the slow check of the password.
        may_come_in = clear_wrong_passwords(user)
        return user if may_come_in and self.user_can_authenticate(user) else None
