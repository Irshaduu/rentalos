"""The docs say what is true: every link leads somewhere, the README names code that is there, and
the guides use the words of the screen (docs/guides/)."""

import ast
import re
from pathlib import Path

import pytest
from django.conf import settings

from apps.users.models import Role
from apps.users.selectors import CODE_TIME

ROOT = Path(__file__).resolve().parent.parent
GUIDES = sorted((ROOT / "docs/guides").glob("*.md"))
DOCS = sorted([*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")])

#: The functions of Django that mark a text for translation, as our code calls them.
MARKS = {"_", "gettext", "gettext_lazy", "ngettext", "ngettext_lazy", "pgettext", "pgettext_lazy"}


def name_of(path):
    return path.relative_to(ROOT).as_posix()


def links_of(path):
    """The address of every link and picture of a doc, but not those in a block of commands."""
    text = re.sub(r"^ *```.*?^ *```", "", path.read_text(encoding="utf-8"), flags=re.M | re.S)
    return re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'\bsrc="([^"]+)"', text)


def steps_of(path):
    """The names GitHub gives to the headings of a doc."""
    return {
        re.sub(r"[^\w -]", "", title).strip().lower().replace(" ", "-")
        for title in re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    }


@pytest.mark.parametrize("path", DOCS, ids=name_of)
def test_every_link_of_a_doc_leads_somewhere(path):
    """On a bad day nobody has the time to look for a step of the runbook."""
    for link in links_of(path):
        if link.startswith(("https://", "http://", "mailto:")):
            continue
        file, _, step = link.partition("#")
        to = (path.parent / file) if file else path
        assert to.exists(), link
        assert not step or step in steps_of(to), link


def part_of_the_runbook(title):
    """What stands under this heading, up to the next one of its size."""
    runbook = (ROOT / "docs/RUNBOOK.md").read_text(encoding="utf-8")
    [size] = re.findall(rf"^(#+) {re.escape(title)}$", runbook, re.MULTILINE)
    return re.search(rf"^#+ {re.escape(title)}$(.+?)^{size} ", runbook, re.M | re.S)[1]


def test_the_runbook_says_when_each_role_begins():
    """The office never begins without the godown: a load that nobody marks Out or counts back keeps
    its pieces (docs/PLAN.md, Decided). And nobody is forgotten."""
    steps = re.findall(r"^\| \d \| (.+?) \|", part_of_the_runbook("The day it goes live"), re.M)

    assert [{role for role in Role if str(role.label) in step} for step in steps] == [
        {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
        {Role.ACCOUNTANT},
    ]


def test_godown_22_the_prices_are_typed_before_the_office_sends_a_bill():
    """The office sends the Missing & Damage bill from its first day, and may not type a price."""
    begins = part_of_the_runbook("The day it goes live").split("### The first day")[0]
    [waits] = [line for line in begins.split("\n- ") if "Missing & Damage bill" in line]
    first_day = part_of_the_runbook("The first day").split("\n")
    [typed] = [line for line in first_day if "purchase price" in line]

    assert "the Owner does" in " ".join(waits.split())
    assert re.match(r"\d\. The Owner ", typed)


def test_the_accountant_reads_the_same_first_day_in_the_guide_and_in_the_runbook():
    """A payment that is left out makes a balance too high, and the customer is asked again."""
    guide = " ".join((ROOT / "docs/guides/accountant.md").read_text(encoding="utf-8").split())
    day = " ".join(part_of_the_runbook("The Accountant's first day").split())

    assert "../RUNBOOK.md#the-accountants-first-day" in guide
    for text in (guide, day):
        assert re.search(r"each one[^.]* on its booking,? with its real day", text)


def test_a_decision_that_is_not_accepted_yet_has_its_proof_in_the_runbook():
    """Or it stays Proposed for good. The list of the decisions says the same as each file."""
    waiting = set()
    listed = (ROOT / "docs/adr/README.md").read_text(encoding="utf-8")
    for file, status in re.findall(r"^\| \[\d+\]\((.+?)\) .* \| (.+?) \|$", listed, re.MULTILINE):
        text = (ROOT / "docs/adr" / file).read_text(encoding="utf-8")
        assert f"**Status:** {status}" in text, file
        if status == "Proposed":
            waiting.add(f"adr/{file}")
    # Only the lines of that list: some steps under it link to a decision too.
    proofs = re.findall(
        r"^- \[ADR-\d+\]\((.+?)\)", part_of_the_runbook("Prove it on staging"), re.MULTILINE
    )

    assert sorted(proofs) == sorted(waiting)


def test_the_code_the_readme_names_is_in_its_file():
    """A stranger opens it to see how a hard part is solved, and which test proves it."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    named = re.findall(r"\[`(\w+)(?:\(\))?`\]\(([^)]+\.py)\)", readme)

    assert named
    for name, file in named:
        code = ast.walk(ast.parse((ROOT / file).read_text(encoding="utf-8")))
        kinds = (ast.FunctionDef, ast.ClassDef)
        assert name in {one.name for one in code if isinstance(one, kinds)}, f"{name} in {file}"


def texts_of_the_screen():
    """Every text marked for translation, in the templates and in the code."""
    texts = set()
    for path in [*ROOT.glob("templates/**/*.html"), *ROOT.glob("apps/*/templates/**/*.html")]:
        page = path.read_text(encoding="utf-8")
        texts |= {two for _, two in re.findall(r"""\{% translate (["'])(.+?)\1""", page)}
        for whole in re.findall(r"\{% blocktranslate.*?%\}(.*?)\{% endblocktranslate", page, re.S):
            texts |= set(re.split(r"\{% plural %\}", re.sub(r"<[^>]+>", "", whole)))
    for path in ROOT.glob("apps/*/*.py"):
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") in MARKS:
                texts |= {one.value for one in call.args if isinstance(one, ast.Constant)}
    return {text for text in texts if isinstance(text, str)}


@pytest.fixture(scope="module")
def on_the_screen():
    """Whether these words stand on a screen. A number or a name in a text is any one word."""
    shapes = []
    for text in texts_of_the_screen():
        parts = re.split(r"\{\{.*?\}\}|%\(\w+\)s", " ".join(text.split()))
        if re.search(r"\w", "".join(parts)):
            shapes.append(re.compile(r"\S+".join(re.escape(part.rstrip(".")) for part in parts)))
    return lambda words: any(shape.fullmatch(words) for shape in shapes)


@pytest.mark.parametrize("path", GUIDES, ids=name_of)
def test_a_word_in_bold_in_a_guide_stands_on_a_screen(path, on_the_screen):
    """Whoever reads the guide looks for that very word. So a button that gets a new word needs it
    in the guides too, and a guide uses bold for nothing else."""
    bold = re.findall(r"\*\*(.+?)\*\*", path.read_text(encoding="utf-8"), re.S)

    assert len(bold) > 10
    assert [one for one in bold if not on_the_screen(" ".join(one.split()))] == []


@pytest.mark.parametrize("path", GUIDES, ids=name_of)
def test_sign_25_a_guide_says_how_long_a_code_and_a_sign_in_last(path):
    """Whoever is asked for a code after a quiet month must not think that something is broken."""
    guide = " ".join(path.read_text(encoding="utf-8").split())

    assert f"within {CODE_TIME.seconds // 60} minutes" in guide
    assert f"for {settings.SESSION_COOKIE_AGE // (60 * 60 * 24)} days" in guide
