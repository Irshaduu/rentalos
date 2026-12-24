"""Django's sessions in the database, with two differences: how long the session of somebody who has
not signed in stays, and what counts as a session's key at all."""

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.backends import db
from django.contrib.sessions.backends.base import VALID_KEY_CHARS

from apps.users.selectors import CODE_DAY


class SessionStore(db.SessionStore):
    def get_session_cookie_age(self):
        """30 days for a person who is signed in (SIGN-25), and a day for a visitor: as long as
        their browser counts its codes (SIGN-10). Anyone can start a session, so one that nobody
        signs in with must not stay (SIGN-41)."""
        if SESSION_KEY in self:
            return super().get_session_cookie_age()
        return int(CODE_DAY.total_seconds())

    def _validate_session_key(self, key):
        """A key as Django makes it. Any other one is no session, so nobody asks PostgreSQL for it:
        one with a NUL in it, which a cookie can hold, would break every page."""
        return super()._validate_session_key(key) and set(key) <= set(VALID_KEY_CHARS)
