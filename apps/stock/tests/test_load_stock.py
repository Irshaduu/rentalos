"""The command that loads the first stock list from a file (STOCK-22, docs/rules/stock.md)."""

import io
from decimal import Decimal

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command

from apps.businesses.tests.factories import GodownFactory
from apps.core.tests.at_once import at_once
from apps.stock.models import CountChange, Item, Why
from apps.stock.selectors import pieces_owned
from apps.stock.services import make_categories
from apps.stock.tests.factories import ItemFactory
from apps.users.models import Role
from apps.users.tests.factories import MembershipFactory

EMAIL = "anjali@example.com"
SAMPLE = settings.BASE_DIR / "docs" / "guides" / "stock-list.csv"

HEADINGS = "Name,Category,Pieces,Rent,Purchase price"
DISH = '"Chafing dish, steel",Serving Vessels,48,180,3200'
LAMP = "Brass lamp,Premium,8,700.50,"

pytestmark = pytest.mark.django_db


def owner_of_a_business(email=EMAIL):
    """An Owner whose business has its godown and its categories."""
    owner = MembershipFactory(owner=True, user__email=email)
    GodownFactory(branch=owner.branch)
    make_categories(owner.business)
    return owner


@pytest.fixture
def owner(db):
    return owner_of_a_business()


@pytest.fixture
def load(tmp_path):
    """Loads a file that holds these rows, or these bytes, and gives back what was said."""

    def run(*rows, end="\n", encoding="utf-8", email=EMAIL):
        file = tmp_path / "list.csv"
        whole = rows[0] if isinstance(rows[0], bytes) else end.join(rows).encode(encoding)
        file.write_bytes(whole)
        out = io.StringIO()
        call_command("load_stock", str(file), email, stdout=out)
        return out.getvalue()

    return run


@pytest.fixture
def refused(load, owner):
    """Loads rows that must be refused, and gives back each line of why, after the first."""

    def run(*rows, **how):
        before = in_stock(owner)
        with pytest.raises(CommandError) as error:
            load(*rows, **how)
        assert in_stock(owner) == before
        return str(error.value).splitlines()[1:]

    return run


def in_stock(owner):
    """Every item of the Owner's business: its category, pieces, rent and purchase price."""
    items = Item.objects.for_business(owner.business).select_related("category")
    pieces = pieces_owned(owner.business, owner.branch, items)
    return {
        item.name: (item.category.name, pieces[item.pk], item.rent, item.purchase_price)
        for item in items
    }


THE_TWO = {
    "Chafing dish, steel": ("Serving Vessels", 48, Decimal("180.00"), Decimal("3200.00")),
    "Brass lamp": ("Premium", 8, Decimal("700.50"), None),
}


# What is loaded


def test_stock_22_every_row_becomes_an_item_with_its_first_count_by_the_owner(load, owner):
    said = load(HEADINGS, DISH, LAMP)

    assert "Items added: 2" in said and str(owner.business) in said
    assert in_stock(owner) == THE_TWO
    counts = CountChange.objects.for_business(owner.business).for_branch(owner.branch)
    assert {(count.why, count.made_by) for count in counts} == {(Why.FIRST, owner.user)}


def test_stock_22_the_list_goes_to_the_business_of_this_owner_only(load, owner):
    other = owner_of_a_business("nisha@example.com")
    ItemFactory(business=other.business, name="Brass lamp")

    load(HEADINGS, DISH, LAMP)

    assert in_stock(owner) == THE_TWO
    assert set(in_stock(other)) == {"Brass lamp"}


@pytest.mark.parametrize(
    ("rows", "how"),
    [
        (
            [
                "Rent,purchase  PRICE,Name,Pieces,Category",
                *[
                    '180,3200,"Chafing dish, steel",48,Serving Vessels',
                    "700.50,,Brass lamp,8,Premium",
                ],
            ],
            {},
        ),
        ([HEADINGS, '"  Chafing  dish, steel ", serving vessels , 48,180 ,3200', LAMP], {}),
        ([HEADINGS, DISH, LAMP, ""], {"encoding": "utf-8-sig", "end": "\r\n"}),
        ([HEADINGS, DISH, LAMP], {"end": "\r"}),
        (
            [
                "Name;Category;Pieces;Rent;Purchase price",
                "Chafing dish, steel;Serving Vessels;48;180;3200",
                "Brass lamp;Premium;8;700.50;",
            ],
            {"end": "\r"},
        ),
        ([HEADINGS + ",,", DISH + ",,", ",,,,,,", "", LAMP + ",,"], {}),
        ([HEADINGS, DISH, "Brass lamp,Premium,8,700.50"], {}),
    ],
    ids=[
        "columns in another order",
        "spaces too many",
        "Excel's mark and line ends",
        "old line ends",
        "semicolons",
        "empty rows and columns",
        "a row that ends early",
    ],
)
def test_stock_22_a_file_as_a_spreadsheet_saves_it_is_read(load, owner, rows, how):
    load(*rows, **how)

    assert in_stock(owner) == THE_TWO


def test_stock_22_the_file_that_excel_saved_is_read(load, owner):
    # Word for word what Excel 16 wrote for "CSV UTF-8", with a row left empty.
    load(
        "Name,Category,Pieces,Rent,Purchase price",
        '"Chafing dish, steel",Serving Vessels,48,180,3200',
        '"Table 24"" wide",Counters,1200,12.5,123456.75',
        ",,,,",
        "നിലവിളക്ക്,premium ,8,700.5,",
        "",
        encoding="utf-8-sig",
        end="\r\n",
    )

    assert in_stock(owner) == {
        "Chafing dish, steel": ("Serving Vessels", 48, Decimal("180"), Decimal("3200")),
        'Table 24" wide': ("Counters", 1200, Decimal("12.50"), Decimal("123456.75")),
        "നിലവിളക്ക്": ("Premium", 8, Decimal("700.50"), None),
    }


def test_stock_22_a_malayalam_name_stays_as_it_is(load, owner):
    load(HEADINGS, "നിലവിളക്ക്,Premium,8,700,")

    assert set(in_stock(owner)) == {"നിലവിളക്ക്"}


def test_stock_1_an_item_may_wait_for_its_pieces(load, owner):
    load(HEADINGS, "Brass lamp,Premium,0,700,")

    assert in_stock(owner)["Brass lamp"][1] == 0


def test_the_sample_list_loads(owner):
    call_command("load_stock", str(SAMPLE), EMAIL, stdout=io.StringIO())

    stock = in_stock(owner)
    assert len(stock) == len(SAMPLE.read_text(encoding="utf-8").splitlines()) - 1
    assert {category for category, *_ in stock.values()} == {
        "Counters",
        "Serving Vessels",
        "Cloths",
        "Premium",
    }


# What is refused


def test_stock_22_every_wrong_row_is_named_at_once_and_nothing_is_saved(load, refused):
    load(HEADINGS, "Brass para,Premium,6,400,7500")

    why = refused(
        HEADINGS,
        DISH,
        'Dessert counter,Counters,4,"1,250.00",15000',
        "",
        "Chair cover,Cloths,500,,120",
        "Plate stand,Furniture,8,250,4500",
        "Water jug,Serving Vessels,1,180,",
        '"chafing  DISH, steel",Serving Vessels,0.5,0,-1',
        "brass para,Premium,6,400,7500",
        ",Premium,6,400,7500",
        "Tea urn,Serving Vessels,8,300,5,500",
        LAMP,
        f"{'Urn ' * 25}ab,Premium,1,300,500",
    )

    assert why == [
        "Row 3, Rent: Type the amount in numbers, like 2950.50, with no commas.",
        "Row 5, Rent: Type an amount.",
        "Row 6, Category: Use one of these: Counters, Serving Vessels, Cloths, Premium.",
        "Row 8, Pieces: Type the pieces as a whole number, like 48, with no commas.",
        "Row 8, Rent: Type an amount above zero.",
        "Row 8, Purchase price: Type an amount above zero.",
        "Row 8, Name: Row 2 has the same name. Take one of them out, or say in the names how "
        "the two differ.",
        "Row 9, Name: The stock has this item already. Take the row out.",
        "Row 10, Name: Type the item's name.",
        "Row 11: A cell is filled in a column with no name. Empty it.",
        "Row 13, Name: Make the name shorter: at most 100 letters. It has 102.",
    ]


def test_stock_22_a_second_run_never_doubles_the_stock(load, refused, owner):
    load(HEADINGS, DISH, LAMP)

    why = refused(HEADINGS, DISH, LAMP)

    assert why == [
        f"Row {row}, Name: The stock has this item already. Take the row out." for row in (2, 3)
    ]
    assert in_stock(owner) == THE_TWO


@pytest.mark.django_db(transaction=True)
def test_stock_22_two_runs_at_one_moment_load_the_list_once(tmp_path):
    owner = owner_of_a_business()
    file = tmp_path / "list.csv"
    file.write_text("\n".join([HEADINGS, DISH, LAMP]), encoding="utf-8")

    def run():
        call_command("load_stock", str(file), EMAIL, stdout=io.StringIO())

    answers = at_once(run, run)

    (error,) = [answer for answer in answers if answer is not None]
    assert isinstance(error, CommandError) and "Row 2, Name: The stock" in str(error)
    assert in_stock(owner) == THE_TWO


def test_stock_22_a_name_whose_letters_were_lost_is_refused(refused):
    (why,) = refused(HEADINGS, "???????,Premium,8,700,")

    assert why.startswith("Row 2, Name: A question mark stands where a letter was lost.")


def test_stock_22_a_wrong_first_row_says_what_is_wrong_with_it(refused):
    assert refused("Name,Category,Pieces,Rent,Purchase prise,Name", DISH) == [
        'Take out the column "Purchase prise", or put its name right.',
        'The column "Name" is there twice.',
        'The column "Purchase price" is missing.',
    ]


@pytest.mark.parametrize(
    ("whole", "why"),
    [
        (b"", "The first row names the columns"),
        (HEADINGS.encode(), "no items under its first row"),
        (HEADINGS.encode("utf-16"), "not a CSV file in UTF-8"),
        ("Name\nKüchen".encode("cp1252"), "not a CSV file in UTF-8"),
        (f'{HEADINGS}\n{DISH}\n"Brass lamp,Premium,8,700,'.encode(), "Row 3 cannot be read"),
    ],
    ids=["empty", "only headings", "another format", "Excel's older CSV", "an open quote mark"],
)
def test_stock_22_a_file_that_cannot_be_read_says_why(load, owner, whole, why):
    with pytest.raises(CommandError, match=why):
        load(whole)

    assert in_stock(owner) == {}


def test_a_file_that_is_not_there_says_so(owner):
    with pytest.raises(CommandError, match="cannot be read"):
        call_command("load_stock", "no-such-list.csv", EMAIL)


def test_stock_22_only_an_owner_stands_behind_a_list(load, owner):
    MembershipFactory(branch=owner.branch, role=Role.ACCOUNTANT, user__email="nisha@example.com")

    for email in ("nobody@example.com", "nisha@example.com"):
        with pytest.raises(CommandError, match="No Owner who is turned on"):
            load(HEADINGS, DISH, email=email)

    assert in_stock(owner) == {}
