"""For a day when email does not work: a code the developer gives an Owner by phone (SIGN-14).

Run on the server, after the Owner has typed their email on the sign-in page:

    uv run python manage.py sign_in_code anjali@example.com
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.formats import time_format

from apps.users.services import remake_sign_in_code


class Command(BaseCommand):
    help = "Makes a sign-in code for an Owner whose browser waits for one, to give by phone."

    def add_arguments(self, parser):
        parser.add_argument("email", help="The Owner's email, as typed on the sign-in page.")

    def handle(self, *args, email, **options):
        made = remake_sign_in_code(email)
        if made is None:
            raise CommandError(
                "This Owner has no open code. Ask them to type their email on the sign-in "
                "page first, then run this again."
            )
        code, record = made
        # When it was asked for, so you can check that it is the Owner's own browser.
        asked = time_format(timezone.localtime(record.created_at))
        ends = time_format(timezone.localtime(record.ends_at))
        self.stdout.write(
            f"Code {code}, for the browser that asked at {asked}. It works until {ends}.\n"
            "Give it to the Owner by phone, never by email or chat."
        )
