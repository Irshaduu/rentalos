"""Sets up a business with its first Owner, for the developer (ADR-0020).

    uv run python manage.py set_up_business "Sample Rentals" "Anjali" anjali@example.com

The Owner then signs in with that email. A business record is never made in the Django
admin (CONTRIBUTING.md).
"""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.users.services import set_up_business


class Command(BaseCommand):
    help = "Sets up a business with its first branch, its godown and its first Owner."

    def add_arguments(self, parser):
        parser.add_argument("name", help="The name of the business.")
        parser.add_argument("owner_name", help="The first Owner's name, as shown on screen.")
        parser.add_argument("owner_email", help="Their own email: how they sign in.")
        # Nobody sees these two until a second one exists (BUS-9).
        parser.add_argument("--branch", default="Main", help="The first branch. Main by default.")
        parser.add_argument("--godown", default="Main", help="Its godown. Main by default.")

    def handle(self, *args, name, owner_name, owner_email, branch, godown, **options):
        try:
            business = set_up_business(
                name=name,
                branch_name=branch,
                godown_name=godown,
                owner_name=owner_name,
                owner_email=owner_email,
            )
        except ValidationError as refused:
            raise CommandError(" ".join(refused.messages)) from refused
        self.stdout.write(f"{business} is ready. Its Owner signs in with {owner_email.strip()}.")
