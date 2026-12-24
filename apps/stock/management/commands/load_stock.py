"""Loads the first stock list from a file, for the developer (STOCK-22).

    uv run python manage.py load_stock stock-list.csv anjali@example.com

The file is a CSV saved from a spreadsheet. The Owner with this email gives the business and its
branch, and stands as who on every first count. Each row goes through the form and the service of
Add an item, so the same rules hold. One wrong row stops the whole load, and every wrong row is
named, so the list is put right in one go.
"""

import csv
import io
import uuid
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.forms import refuse
from apps.core.text import tidy
from apps.stock.forms import NewItemForm
from apps.stock.models import Category, Item
from apps.stock.services import add_item
from apps.users.selectors import membership_of, owner_by_email

#: The boxes of Add an item that a list fills, each with the name of its column.
COLUMNS = {
    "name": "Name",
    "category": "Category",
    "pieces": "Pieces",
    "rent": "Rent",
    "purchase_price": "Purchase price",
}

SAVE_AGAIN = 'Save the list from the spreadsheet again, as "CSV UTF-8", and load that file.'


class Command(BaseCommand):
    help = "Loads the first stock list from a CSV file: all of its items, or none."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path, help="The list, saved from a spreadsheet as CSV.")
        parser.add_argument("owner_email", help="The email an Owner of the business signs in with.")

    def handle(self, *args, file, owner_email, **options):
        owner = owner_by_email(owner_email)
        if owner is None:
            raise CommandError("No Owner who is turned on has this email.")
        member = membership_of(owner)
        rows = rows_of(file)
        load(member.business, member.branch, owner, rows)
        self.stdout.write(f"{member.business}: every row is saved. Items added: {len(rows)}.")


def rows_of(file):
    """The filled rows of the file: the number of each one in the spreadsheet, and its cells by the
    box they fill. A cell in a column with no name stands under None."""
    try:
        # Excel puts a mark at the start of its file. This reads a file with it or without it.
        text = file.read_text(encoding="utf-8-sig", newline="")
    except OSError as error:
        raise CommandError(f"The file cannot be read: {error.strerror}.") from error
    except UnicodeDecodeError as error:
        raise CommandError(f"This is not a CSV file in UTF-8. {SAVE_AGAIN}") from error

    # Excel writes semicolons where a comma is the decimal sign. No column's name holds either.
    first_line = io.StringIO(text, newline="").readline()
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    lines = []
    try:
        for line in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True):
            lines.append([tidy(cell) for cell in line])
    except csv.Error as error:
        raise CommandError(
            f"Row {len(lines) + 1} cannot be read: its quote marks do not close. {SAVE_AGAIN}"
        ) from error

    boxes = boxes_of(lines[0] if lines else [])
    rows = []
    for number, cells in enumerate(lines[1:], start=2):
        if not any(cells):
            continue
        # A spreadsheet may leave out the empty cells at the end of a row.
        row = dict.fromkeys(COLUMNS, "")
        for place, cell in enumerate(cells):
            box = boxes[place] if place < len(boxes) else None
            if box or cell:
                row[box] = cell
        rows.append((number, row))
    if not rows:
        raise CommandError("The file has no items under its first row.")
    return rows


def boxes_of(headings):
    """The box that each column fills, in the file's own order. A column with no name fills none.

    A column that is not known is refused, not left out: it may be one of ours, spelled wrong, and
    then every item would lose its purchase price with no word."""
    by_heading = {heading.lower(): box for box, heading in COLUMNS.items()}
    unknown = [heading for heading in headings if heading and heading.lower() not in by_heading]
    boxes = [by_heading.get(heading.lower()) for heading in headings]
    problems = [f'Take out the column "{heading}", or put its name right.' for heading in unknown]
    for box, heading in COLUMNS.items():
        if box not in boxes:
            problems.append(f'The column "{heading}" is missing.')
        elif boxes.count(box) > 1:
            problems.append(f'The column "{heading}" is there twice.')
    if problems:
        named = ", ".join(COLUMNS.values())
        raise CommandError(
            "\n".join([f"The first row names the columns: {named}, in any order.", *problems])
        )
    return boxes


@transaction.atomic
def load(business, branch, owner, rows):
    """Saves an item for each row, or refuses them all and says why for each wrong one."""
    categories = list(Category.objects.for_business(business).order_by("place"))
    keys = {category.name.lower(): category.pk for category in categories}
    pick_one = f"Use one of these: {', '.join(category.name for category in categories)}."
    in_stock = {
        name.lower() for name in Item.objects.for_business(business).values_list("name", flat=True)
    }

    problems = []
    row_of_name = {}
    for number, row in rows:
        if None in row:
            # Its cells may stand one place too far, so a word about each would only confuse.
            problems.append(f"Row {number}: A cell is filled in a column with no name. Empty it.")
            continue
        typed = row | {"category": keys.get(row["category"].lower())}
        form = NewItemForm(typed, business=business, with_purchase_price=True)
        if "category" in form.errors:
            del form.errors["category"]
            form.add_error("category", pick_one)
        name = row["name"].lower()
        if "?" in name:
            form.add_error("name", f"A question mark stands where a letter was lost. {SAVE_AGAIN}")
        if name in in_stock:
            form.add_error("name", "The stock has this item already. Take the row out.")
        elif name and name in row_of_name:
            form.add_error(
                "name",
                f"Row {row_of_name[name]} has the same name. Take one of them out, or say in the "
                "names how the two differ.",
            )
        row_of_name.setdefault(name, number)
        if form.is_valid():
            # PostgreSQL has the last word, like when somebody adds an item at this moment.
            try:
                add_item(business, branch, uuid.uuid7(), owner, **form.cleaned_data)
            except ValidationError as refused:
                refuse(form, refused)
        for box, reasons in form.errors.items():
            column = f", {COLUMNS[box]}" if box in COLUMNS else ""
            problems.append(f"Row {number}{column}: {' '.join(reasons)}")
    if problems:
        raise CommandError(
            "\n".join(
                ["Nothing was saved. Put this right in the spreadsheet, then load it again:"]
                + problems
            )
        )
