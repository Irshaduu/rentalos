"""Every query asks for its business, and for its branch (BUS-5, ADR-0014).

A forgotten for_business() shows one business's records to another, and until
row-level security comes, PostgreSQL would not stop it. So this test reads every
query in apps/. It reads the code with Python's own parser, not as lines of text,
so a call written on two lines cannot get past it, and a word in a docstring
cannot set it off.

A query that truly cannot start there says why, on its own lines or in a comment on
the line above:

    # not for_business: this is how a request finds its business.

A record with a branch that truly spans branches says # not for_branch: and why.

A query on a payment also says which rows it reads (ADR-0024): .counted(), .corrected(), or both
with a line that says why. A corrected payment in a sum would count twice. So does a query on a
final bill: .counted(), .cancelled(), or both.

    # with corrected: the page shows the wrong ones too, marked.
    # with cancelled: its number is on a paper that somebody holds.

A form's link field queries by itself too, with no code of ours to read. So it starts
empty, and the form fills it for its business: the check stands at the end.
"""

import ast
import re
from pathlib import Path

import pytest
from django import forms
from django.conf import settings
from django.db import models
from django.test.utils import isolate_apps
from test_business_records import BUSINESS_WIDE_MODELS, NOT_BUSINESS_MODELS

from apps.businesses.models import Branch, BusinessModel

APPS = Path(settings.BASE_DIR) / "apps"

SHORTCUTS = {"get_object_or_404", "get_list_or_404", "aget_object_or_404", "aget_list_or_404"}


def scanned_files():
    """Every Python file in apps/, except tests and migrations, which never run on a
    page, and admin.py, because the Django admin is not scoped (ADR-0014)."""
    return [
        path
        for path in APPS.rglob("*.py")
        if path.name != "admin.py"
        and not {"tests", "migrations"} & set(path.relative_to(APPS).parts)
    ]


def goes_on_to(node, method, parents):
    """Whether this code goes straight on to a call of this method."""
    attribute = parents.get(node)
    return (
        isinstance(attribute, ast.Attribute)
        and attribute.attr == method
        and isinstance(parents.get(attribute), ast.Call)
    )


def objects_problem(node, parents, no_business, business_wide):
    """What is wrong with one Model.objects, or None when it starts as it must."""
    match node.value:
        case ast.Name(id=model) | ast.Attribute(attr=model):
            pass
        case _:
            model = None
    if model in no_business:
        return None
    # No rows at all: a form's link field starts like this.
    if goes_on_to(node, "none", parents):
        return None
    if not goes_on_to(node, "for_business", parents):
        return "business", "it does not start with for_business()"
    # Anything not known to be business-wide must ask, so an alias or
    # type(record).objects cannot get past.
    if model not in business_wide and not goes_on_to(parents[parents[node]], "for_branch", parents):
        return "branch", "it may have a branch, but for_branch() does not come right after"
    return None


def call_problem(node):
    """What is wrong with one call that can query by itself, or None."""
    match node.func:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            pass
        case _:
            return None
    if name in SHORTCUTS:
        klass = (kw.value for kw in node.keywords if kw.arg == "klass")
        first = node.args[0] if node.args else next(klass, None)
        # A call here is a query, which the check on .objects reads by itself.
        if not isinstance(first, ast.Call):
            return "business", f"{name}(Model, ...) queries by itself; give it a for_business()"
    if name == "modelformset_factory":
        return "business", "a model form set shows every business's rows by default"
    if name == "as_view" and any(kw.arg == "model" for kw in node.keywords):
        return "business", "as_view(model=...) queries by itself"
    if name in {"raw", "cursor"}:
        return "business", "raw SQL never asks for a business"
    return None


def problem_of(node, parents, no_business, business_wide):
    """The word its reason must use, and what is wrong; or None when nothing is."""
    match node:
        case ast.Attribute(attr="objects"):
            return objects_problem(node, parents, no_business, business_wide)
        case ast.Attribute(
            attr="_default_manager" | "_base_manager" | "default_manager" | "base_manager" as name
        ):
            return "business", f"{name} goes around for_business()"
        case ast.Call():
            return call_problem(node)
        case (
            ast.Assign(targets=[ast.Name(id="model")]) | ast.AnnAssign(target=ast.Name(id="model"))
        ):
            owner = parents[node]
            if isinstance(owner, ast.ClassDef) and owner.name != "Meta":
                return "business", "a class-based view's model = queries by itself"
    return None


def says_why(node, reason, parents, lines):
    """Whether a comment gives this kind of reason, like "not for_business", on the statement's
    lines or the line above."""
    statement = node
    while not isinstance(statement, ast.stmt):
        statement = parents[statement]
    first = statement.lineno - 1
    own = lines[first : node.end_lineno]
    # The line above counts only as a comment of its own: the end of the last
    # statement is that statement's reason.
    above = [line for line in lines[max(first - 1, 0) : first] if line.lstrip().startswith("#")]
    given = re.compile(rf"# {reason}: \S")
    return any(given.search(line) for line in [*above, *own])


def query_problems(source, no_business=frozenset(), business_wide=frozenset()):
    """What breaks the rule in this code: a list of (line number, what is wrong)."""
    tree = ast.parse(source)
    lines = source.splitlines()
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    found = []
    for node in ast.walk(tree):
        problem = problem_of(node, parents, no_business, business_wide)
        if problem and not says_why(node, f"not for_{problem[0]}", parents, lines):
            found.append((node.lineno, problem[1]))
    return sorted(found)


def model_names(labels):
    return {label.split(".")[1] for label in labels}


def locks_and_joins(source):
    """The lines of the queries that lock their rows and join others too. A save that waited for
    the lock would get the row as it is now beside the linked row as it was, or no row at all
    when the link changed, because PostgreSQL checks the join again with the old linked row."""
    lock_or_join = {"select_for_update", "select_related"}
    lines = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in lock_or_join:
            below = node.value
            while isinstance(below, ast.Call | ast.Attribute):
                if isinstance(below, ast.Attribute) and below.attr in lock_or_join - {node.attr}:
                    lines.append(node.lineno)
                below = below.func if isinstance(below, ast.Call) else below.value
    return lines


def test_a_locking_query_joins_nothing():
    found = {
        str(path): locks_and_joins(path.read_text(encoding="utf-8")) for path in scanned_files()
    }

    assert {name: lines for name, lines in found.items() if lines} == {}


@pytest.mark.parametrize(
    "source",
    [
        'Item.objects.select_for_update().select_related("category")',
        'Item.objects.select_related("category").select_for_update(of=("self",))',
        'Item.objects.select_related("category").filter(pk=1).select_for_update()',
    ],
)
def test_a_query_that_locks_and_joins_is_caught(source):
    assert locks_and_joins(source) == [1]


def test_a_lock_alone_and_a_join_alone_pass():
    assert locks_and_joins("Item.objects.select_for_update().get(pk=1)") == []
    assert locks_and_joins('Item.objects.select_related("category").get(pk=1)') == []


def plain_locks(source):
    """The lines that lock rows without no_key=True. A plain lock also stops a save that only
    links to the row, and then two saves can stop each other for good (ADR-0021)."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "select_for_update"
        and not any(
            word.arg == "no_key" and isinstance(word.value, ast.Constant) and word.value.value
            for word in node.keywords
        )
    ]


def test_every_lock_leaves_the_links_to_its_rows_free():
    found = {str(path): plain_locks(path.read_text(encoding="utf-8")) for path in scanned_files()}

    assert {name: lines for name, lines in found.items() if lines} == {}


def test_a_plain_lock_is_caught_and_one_with_no_key_passes():
    assert plain_locks("Item.objects.select_for_update().get(pk=1)") == [1]
    assert plain_locks("Item.objects.select_for_update(no_key=False).get(pk=1)") == [1]
    assert plain_locks("Item.objects.select_for_update(no_key=True).get(pk=1)") == []


def test_bus_5_every_query_in_the_apps_asks_for_its_business_and_its_branch():
    files = scanned_files()
    # A floor, so a scan that read nothing cannot pass for clean.
    assert files
    no_business = model_names(NOT_BUSINESS_MODELS)
    business_wide = model_names(BUSINESS_WIDE_MODELS)

    found = [
        f"{path.relative_to(settings.BASE_DIR)}:{number}: {what}"
        for path in files
        for number, what in query_problems(
            path.read_text(encoding="utf-8"), no_business, business_wide
        )
    ]

    assert not found, "Start with for_business(), or say why on the line above:\n" + "\n".join(
        found
    )


def test_the_scan_reads_the_files_with_queries_and_leaves_out_the_rest():
    names = {str(path.relative_to(APPS).as_posix()) for path in scanned_files()}

    assert {"businesses/models.py", "stock/selectors.py", "users/middleware.py"} <= names
    assert "users/admin.py" not in names
    assert not [name for name in names if "/tests/" in name or "/migrations/" in name]


# Planted code: Item is business-wide, User has no business, and any other model, like
# Booking, has a branch.
def planted_problems(source):
    return query_problems(source, no_business={"User"}, business_wide={"Item"})


@pytest.mark.parametrize(
    "source",
    [
        "Item.objects.all()",
        "Item.objects.get(pk=1)",
        "Item.objects.create(a=1)",
        "Item.objects.filter(a=1).for_business(b)",
        "models.Item.objects.all()",
        "items = Item.objects",
        "Item.objects.for_business",
        "self.model.objects.all()",
        "type(record).objects.all()",
        "Prefetch('items', queryset=Item.objects.all())",
        "Item._default_manager.all()",
        "Item._base_manager.all()",
        "Item._default_manager.for_business(b)",
        "Item._meta.default_manager.all()",
        "Item._meta.base_manager.all()",
        "get_object_or_404(Item, pk=1)",
        "get_object_or_404(\n    Item,\n    pk=1,\n)",
        "get_object_or_404(models.Item, pk=1)",
        "get_object_or_404(klass=Item, pk=1)",
        "shortcuts.get_object_or_404(Item, pk=1)",
        "get_list_or_404(Item, a=1)",
        "aget_object_or_404(Item, pk=1)",
        "aget_list_or_404(Item, a=1)",
        "modelformset_factory(Item)",
        "class ItemList(ListView):\n    model = Item\n",
        "class ItemList(ListView):\n    model: type = Item\n",
        "ListView.as_view(model=Item)",
        "Item.objects.for_business(b).raw('select 1')",
        "connection.cursor()",
        "connections['default'].cursor()",
        "django.db.connection.cursor()",
        "Item.objects.for_business(b)\nItem.objects.all()",
    ],
)
def test_bus_5_a_query_with_no_business_is_caught(source):
    assert planted_problems(source)


@pytest.mark.parametrize(
    "source",
    [
        "Booking.objects.for_business(b)",
        "Booking.objects.for_business(b).filter(a=1)",
        "Booking.objects.for_business(b).filter(a=1).for_branch(br)",
        "get_object_or_404(Booking.objects.for_business(b), pk=1)",
        "models.Booking.objects.for_business(b)",
        "self.model.objects.for_business(b)",
        "type(record).objects.for_business(b)",
    ],
)
def test_bus_5_a_record_that_may_have_a_branch_and_does_not_ask_for_it_is_caught(source):
    assert "for_branch" in planted_problems(source)[0][1]


def test_a_problem_names_its_line():
    assert planted_problems("x = 1\n\nItem.objects.all()")[0][0] == 3


@pytest.mark.parametrize(
    "source",
    [
        "Item.objects.for_business(b)",
        "Item.objects.for_business(b).filter(a=1).first()",
        "models.Item.objects.for_business(b)",
        "items = (\n    Item.objects.for_business(b)\n    .filter(a=1)\n    .first()\n)",
        "get_object_or_404(Item.objects.for_business(b), pk=1)",
        "get_object_or_404(klass=Item.objects.for_business(b), pk=1)",
        "Booking.objects.for_business(b).for_branch(br).filter(a=1)",
        "models.Booking.objects.for_business(b).for_branch(br)",
        "get_object_or_404(Booking.objects.for_business(b).for_branch(br), pk=1)",
        "Booking.objects.none()",
        "User.objects.filter(a=1)",
        "models.User.objects.filter(a=1)",
        "class ItemForm(ModelForm):\n    class Meta:\n        model = Item\n",
        "model = Item",
        "def view():\n    model = Item\n",
        "HomePage.as_view()",
        "objects = ItemQuerySet.as_manager()",
        "text = 'Item.objects.all()'",
        '"""Item.objects.all() in a docstring."""',
        "# Item.objects.all() in a comment",
    ],
)
def test_good_code_passes(source):
    assert planted_problems(source) == []


@pytest.mark.parametrize(
    "source",
    [
        "# not for_business: a good reason\nItem.objects.all()",
        "Item.objects.all()  # not for_business: a good reason",
        "# not for_business: a good reason\nitems = (\n    Item.objects.all()\n)",
        "items = (\n    # not for_business: a good reason\n    Item.objects.all()\n)",
        "# not for_business: a good reason\nItem._base_manager.all()",
        "# not for_branch: the Owner sees every branch\nBooking.objects.for_business(b)",
    ],
)
def test_a_line_that_says_why_passes(source):
    assert planted_problems(source) == []


@pytest.mark.parametrize(
    "source",
    [
        # The wrong word, no reason at all, a reason too far above, and another
        # statement's reason.
        "# not for_branch: the wrong word\nItem.objects.all()",
        "# not for_business:\nItem.objects.all()",
        "# not for_business: a good reason\nx = 1\nItem.objects.all()",
        "# not for_business: this query only\nItem.objects.all()\nItem.objects.all()",
        "Item.objects.all()  # not for_business: this query only\nItem.objects.all()",
    ],
)
def test_a_line_that_does_not_really_say_why_is_caught(source):
    assert planted_problems(source)


# ---------------------------------------------------------------------------
# Money: a query says which rows it reads.


#: Each model that keeps its wrong rows, marked: the two ways to pick, and the words of a query
#: that reads both.
MARKED_ROWS = {
    "Payment": ({"counted", "corrected"}, "with corrected"),
    "FinalBill": ({"counted", "cancelled"}, "with cancelled"),
}


def chain_calls(node, parents):
    """The methods that a Model.objects goes on to call, along its own chain."""
    called = set()
    attribute = parents.get(node)
    while isinstance(attribute, ast.Attribute) and isinstance(parents.get(attribute), ast.Call):
        called.add(attribute.attr)
        attribute = parents.get(parents[attribute])
    return called


def which_rows_problems(source):
    """The lines of the queries on such a model that do not say which rows they read."""
    tree = ast.parse(source)
    lines = source.splitlines()
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        match node:
            case ast.Attribute(
                attr="objects", value=ast.Name(id=model) | ast.Attribute(attr=model)
            ):
                pass
            case _:
                continue
        if model not in MARKED_ROWS:
            continue
        picks, reads_both = MARKED_ROWS[model]
        picked = chain_calls(node, parents) & (picks | {"none"})
        if not picked and not says_why(node, reads_both, parents, lines):
            found.append(node.lineno)
    return sorted(found)


def test_adr_0024_every_query_on_payments_and_final_bills_says_which_rows_it_reads():
    found = {
        str(path): which_rows_problems(path.read_text(encoding="utf-8")) for path in scanned_files()
    }

    assert {name: lines for name, lines in found.items() if lines} == {}, (
        "Choose counted(), or corrected() or cancelled(), or say why on the line above "
        "(# with corrected: ... or # with cancelled: ...)."
    )


@pytest.mark.parametrize(
    "source",
    [
        "Payment.objects.for_business(b).for_branch(br)",
        "Payment.objects.for_business(b).for_branch(br).filter(a=1).first()",
        "models.Payment.objects.for_business(b).for_branch(br)",
        "get_object_or_404(Payment.objects.for_business(b).for_branch(br), pk=1)",
        "payments = Payment.objects",
        "# with corrected:\nPayment.objects.for_business(b)",
        "# not for_branch: another reason\nPayment.objects.for_business(b)",
        "# with corrected: a reason\nx = 1\nPayment.objects.for_business(b)",
        "FinalBill.objects.for_business(b).for_branch(br)",
        "FinalBill.objects.for_business(b).corrected()",
        "# with corrected: the word of the other one\nFinalBill.objects.for_business(b)",
    ],
)
def test_a_query_on_payments_that_does_not_say_which_is_caught(source):
    assert which_rows_problems(source)


@pytest.mark.parametrize(
    "source",
    [
        "Payment.objects.for_business(b).for_branch(br).counted()",
        "rows = (\n    Payment.objects.for_business(b)\n    .for_branch(br)\n    .corrected()\n)",
        "Payment.objects.for_business(b).filter(a=1).counted().first()",
        "# with corrected: a key names one payment\nPayment.objects.for_business(b)",
        "Payment.objects.none()",
        "FinalBill.objects.for_business(b).for_branch(br).counted()",
        "FinalBill.objects.for_business(b).for_branch(br).cancelled()",
        "# with cancelled: a number names one bill\nFinalBill.objects.for_business(b)",
        "Item.objects.for_business(b)",
        "objects = PaymentQuerySet.as_manager()",
    ],
)
def test_a_query_on_payments_that_says_which_passes(source):
    assert which_rows_problems(source) == []


# ---------------------------------------------------------------------------
# Forms: a link field that Django makes by itself lists the records of every business.


def links_that_start_full(form_class):
    """Each link field to a business record that does not start empty."""
    return [
        name
        for name, field in form_class.base_fields.items()
        if isinstance(field, forms.ModelChoiceField)
        and issubclass(field.queryset.model, BusinessModel)
        and not field.queryset.query.is_empty()
    ]


def test_bus_5_every_link_field_on_a_form_starts_empty(our_forms):
    found = {form: names for form in our_forms if (names := links_that_start_full(form))}

    assert found == {}, "Use queryset=Model.objects.none(), and fill it in __init__."


@isolate_apps("apps.businesses")
def test_bus_5_a_link_field_django_makes_by_itself_is_caught():
    class Planted(BusinessModel):
        branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")

        class Meta(BusinessModel.Meta):
            app_label = "businesses"

    class PlantedForm(forms.ModelForm):
        class Meta:
            model = Planted
            fields = ["branch"]

    assert links_that_start_full(PlantedForm) == ["branch"]


def test_bus_5_a_link_field_with_every_row_is_caught_and_an_empty_one_passes():
    class PlantedForm(forms.Form):
        full = forms.ModelChoiceField(queryset=Branch.objects.all())
        empty = forms.ModelChoiceField(queryset=Branch.objects.none())
        many = forms.ModelMultipleChoiceField(queryset=Branch.objects.all())

    assert links_that_start_full(PlantedForm) == ["full", "many"]
