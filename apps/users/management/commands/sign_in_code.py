"""For an Owner whom no email reaches: a code the developer gives them by phone (SIGN-14).

Run on the server. The Owner types the code in the box of the sign-in page, on any device:

    uv run python manage.py sign_in_code anjali@example.com
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.formats import time_format

from apps.users.selectors import shown_code
from apps.users.services import make_phone_code


class Command(BaseCommand):
    help = "Makes a sign-in code for an Owner whom no email reaches, to give by phone."

    def add_arguments(self, parser):
        parser.add_argument("email", help="The email the Owner signs in with.")

    def handle(self, *args, email, **options):
        made = make_phone_code(email)
        if made is None:
            raise CommandError("No Owner who is turned on has this email.")
        code, record = made
        ends = time_format(timezone.localtime(record.ends_at))
        # Whoever types it gets in as the Owner, so the call goes out from the developer.
        self.stdout.write(
            f"Code {shown_code(code)}. It works once, on any device, until {ends}.\n"
            "Call the Owner on the number you know and read it to them. Never send it by "
            "email or chat, and never give it to someone who called you."
        )
