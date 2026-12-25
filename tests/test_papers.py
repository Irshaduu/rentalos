"""What every paper shares (docs/rules/papers.md, ADR-0023): one template for the screen and the
file, the business at the top, pages that break well, and nothing read from outside.

The papers come from their own apps, so a small one stands in for them here (sample_paper.py). What
each paper says, and who may open it, is tested in its app. Making a PDF is slow, so only what
needs one makes one.
"""

import gc
import re
import urllib.request
from pathlib import Path

import pytest
from django.conf import settings
from django.http import Http404
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.urls import reverse
from fontTools.ttLib import TTFont
from sample_paper import SAMPLE, sample_context

from apps.core import pdf
from apps.core.pdf import ORIGIN, lay_out, pdf_answer, render_pdf
from apps.core.tests.page_reader import paper_in
from apps.core.tests.paper_reader import MM, POINT, boxes, cells, foot, pages_of, rows
from apps.core.tests.photos import two_colours
from apps.users.models import BusinessDetails
from apps.users.selectors import details_of, letterhead_files, logo_bytes
from apps.users.services import logo_from
from apps.users.tests.factories import BusinessDetailsFactory, MembershipFactory

pytestmark = pytest.mark.usefixtures("sample_paper")


@pytest.fixture
def details():
    """The details of a business, made without a database."""
    return BusinessDetailsFactory.build()


def laid_out(details, groups=None, **others):
    """The sample's pages, written too, so the document knows the fonts it used."""
    groups = groups or {"Vessels": 3}
    return pages_of(SAMPLE, sample_context(details, groups, **others), letterhead_files(details))


# ---------------------------------------------------------------------------
# One paper, on the screen and in the file


@pytest.mark.django_db
def test_paper_1_the_page_and_the_file_show_one_paper(client):
    member = MembershipFactory(owner=True)
    details = BusinessDetailsFactory(business=member.business)
    client.force_login(member.user)

    page = client.get(reverse("sample")).content.decode()
    file = render_to_string("paper.html", {**sample_context(details), "paper": SAMPLE})

    assert details.name in paper_in(page)
    assert paper_in(page) == paper_in(file)


PAPERS = [
    template
    for folder in ("templates", "apps", "tests/templates")
    for template in Path(settings.BASE_DIR, folder).rglob("*.html")
    if re.search(r'class="paper[" _]', template.read_text(encoding="utf-8"))
    and "paper-frame" not in template.read_text(encoding="utf-8")
]


def test_book_19_what_is_for_the_godown_is_on_no_paper_but_the_loading_sheet():
    """The others go to the customer."""
    says_it = {one.name for one in PAPERS if "for_godown" in one.read_text(encoding="utf-8")}

    assert says_it == {"loading_sheet.html"}


@pytest.mark.parametrize("template", PAPERS, ids=lambda template: template.name)
def test_paper_1_a_paper_uses_only_the_styles_that_its_file_has_too(template):
    """The file loads paper.css and not the components of the screens. A class of theirs would
    change the paper on the screen alone."""
    html = template.read_text(encoding="utf-8")
    used = {name for names in re.findall(r'class="([^"{]+)"', html) for name in names.split()}
    css = Path(settings.BASE_DIR, "static/css/paper.css").read_text(encoding="utf-8")

    assert used
    assert {name for name in used if f".{name}" not in css} == set()


def test_the_papers_are_found():
    assert {"letterhead.html", "sample_paper.html"} <= {template.name for template in PAPERS}


def test_paper_2_a_paper_is_a4_black_on_white_and_in_large_type(details):
    (page,) = laid_out(details).pages

    assert (round(page.width * MM), round(page.height * MM)) == (210, 297)
    texts = [box for box in boxes(page, "TextBox") if box.text.strip()]
    assert min(box.style["font_size"] for box in texts) * POINT >= 9
    colours = {tuple(round(part, 2) for part in box.style["color"].coordinates) for box in texts}
    assert all(max(colour) <= 0.1 for colour in colours), colours
    # The page of the app is grey, and dark at night. None of that reaches the file.
    sheet = page._page_box
    grounds = [sheet.canvas_background, *(box.background for box in [sheet, *sheet.descendants()])]
    assert [ground.color for ground in grounds if ground and ground.color.alpha] == []


def test_paper_2_every_letter_comes_from_the_font_in_the_file(details):
    fonts = {font.family for font in laid_out(details).fonts.values()}

    # The rupee sign too, so no server and no phone puts in a font of its own.
    assert fonts == {"Bill Sans"}


# ---------------------------------------------------------------------------
# The top of every paper


def top_of(details):
    html = render_to_string(
        "components/letterhead.html", {"details": details, "what": "Estimate", "which": "0042"}
    )
    words = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    return html, words


def test_paper_3_the_top_shows_the_business_and_which_paper_it_is(details):
    html, words = top_of(details)

    assert words == (
        f"{details.name} 12 Market Road Sample Town 600001 90000 00001 , 90000 00002 Estimate 0042"
    )
    # The lines of the address are kept, for the stylesheet to show.
    assert "12 Market Road\nSample Town 600001" in html
    assert f'src="{reverse("users:logo", args=[details.pk])}"' in html


@pytest.mark.django_db
def test_paper_3_an_old_paper_keeps_the_details_of_its_day():
    old = BusinessDetailsFactory(name="Old Name")
    new = BusinessDetailsFactory(business=old.business, name="New Name", logo=b"")

    assert details_of(old.business) == new
    assert "Old Name" in top_of(old)[1]
    assert letterhead_files(old) == {
        reverse("users:logo", args=[old.pk]): (logo_bytes(old.business, old.pk), "image/png")
    }


@pytest.mark.parametrize("phone", ["phone", "second_phone"])
def test_paper_3_one_phone_stands_alone(details, phone):
    setattr(details, phone, "")

    assert re.search(r"600001 90000 0000[12] Estimate", top_of(details)[1])


def test_paper_17_until_the_details_are_filled_in_only_the_name_shows():
    details = BusinessDetails(name="Sample Rentals")
    html, words = top_of(details)

    assert words == "Sample Rentals Estimate 0042"
    assert "<img" not in html
    assert letterhead_files(details) == {}
    assert len(laid_out(details).pages) == 1


@pytest.mark.parametrize(
    ("size", "printed"),
    # The first reaches its height first, and the second, a long and low one, its width.
    [((200, 80), (50, 20)), ((800, 100), (56, 7))],
)
def test_paper_18_the_logo_is_at_most_56_mm_wide_and_20_mm_high(details, size, printed):
    details.logo = logo_from(two_colours(*size))
    (logo,) = boxes(laid_out(details).pages[0], "BlockReplacedBox")

    assert (round(logo.width * MM), round(logo.height * MM)) == printed


# ---------------------------------------------------------------------------
# A longer paper


# Without their rules in paper.css, the total would stand alone on the second page with 11 lines,
# and the name of the second group at the foot of the first page with 16.
@pytest.mark.parametrize("lines", [11, 12, 15, 16, 17])
def test_paper_4_a_long_paper_breaks_between_its_rows(details, lines):
    document = laid_out(details, {"Vessels": lines, "Cloths": 5})
    pages = [rows(page) for page in document.pages]

    assert len(pages) == 2
    for number, page in enumerate(pages, start=1):
        # The names of the columns again, never alone, and never the name of a group alone.
        assert page[0] == "head"
        assert page[-1] in ("line", "total")
        assert foot(document.pages[number - 1]) == ["Sample 0042, 24 Dec 2025", f"{number} / 2"]
    assert sum(page.count("line") for page in pages) == lines + 5
    # The total stays with the last line.
    assert pages[-1][-2:] == ["line", "total"]


def test_paper_4_a_row_is_never_cut_in_two(details):
    # One name so long that its row reaches past the foot of the first page.
    context = sample_context(details, {"Vessels": 14})
    (_, lines), *_ = context["groups"]
    lines[-1]["item"] = "A very long name of a vessel " * 40
    document = lay_out(SAMPLE, context, letterhead_files(details))

    assert [rows(page).count("line") for page in document.pages] == [13, 1]


# ---------------------------------------------------------------------------
# The figures


@pytest.mark.parametrize("template", PAPERS, ids=lambda template: template.name)
def test_paper_5_every_figure_on_a_paper_has_a_style(template):
    """The two styles a paper has (docs/DESIGN.md, Numbers and dates): "2g" for an amount, "0g" for
    pieces. Not "-2g", which drops the paise of a whole amount. Which of the two a cell needs, the
    test of each paper says from what it prints, as the next one does."""
    html = template.read_text(encoding="utf-8")
    used = re.findall(r'floatformat(:"[^"]*")?', html)
    cells = re.findall(r'<td class="paper__number">(.*?)</td>', html, re.DOTALL)
    figures = [figure for cell in cells for figure in re.findall(r"{{(.*?)}}", cell)]

    assert set(used) <= {':"2g"', ':"0g"'}
    assert [figure for figure in figures if "|floatformat:" not in figure] == []


def test_paper_5_an_amount_is_printed_with_two_decimals(details):
    (page,) = laid_out(details, {"Vessels": 2}).pages

    assert cells(page) == [
        *("Item", "Pieces", "Rent, \u20b9", "Amount, \u20b9"),
        "Vessels",
        *("Vessels 1", "1,200", "17.50", "21,000.00"),
        *("Vessels 2", "1,200", "17.50", "21,000.00"),
        *("Rent in all, \u20b9", "42,000.00"),
    ]


# ---------------------------------------------------------------------------
# The file


def test_paper_6_and_7_the_file_opens_or_is_saved_under_its_name(details):
    context = sample_context(details)
    for address, way in (("/", "inline"), ("/?download", "attachment")):
        answer = pdf_answer(
            RequestFactory().get(address), SAMPLE, context, letterhead_files(details)
        )

        assert answer["Content-Type"] == "application/pdf"
        name = 'filename="Example Events Sample 0042.pdf"'
        assert answer["Content-Disposition"] == f"{way}; {name}"
        assert answer.content.startswith(b"%PDF-")


#: Words that would make a page read something, wherever a person can type.
NASTY = [
    '<img src="https://example.com/a.png">',
    '"><img src=//example.com/b.png>',
    '<link rel="stylesheet" href="file:///C:/Windows/win.ini">',
    '<link rel="attachment" href="file:///etc/passwd">',
    "<style>@import url(https://example.com/c.css)</style>",
    '<svg><image href="https://example.com/d.png"/></svg>',
    '<object data="https://example.com/e.svg"></object>',
    '<p style="background: url(https://example.com/f.png)">',
    "</title></head><body><img src='/users/'>",
    '{% include "base.html" %}{{ details }}',
    "url(https://example.com/g.png)",
    "https://example.com/h.png",
]


@pytest.fixture
def asked(monkeypatch):
    """Every address a PDF asks for. Whatever would open one by itself fails."""
    reader = pdf._own_files_only_class()
    real, addresses = reader.fetch, []

    def fetch(self, url, headers=None):
        addresses.append(url)
        return real(self, url, headers)

    def never(*args, **options):
        raise AssertionError("A PDF opened an address by itself.")

    monkeypatch.setattr(reader, "fetch", fetch)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", never)
    pdf._fonts.cache_clear()
    return addresses


def test_paper_9_nothing_a_person_types_makes_the_server_read_a_file_or_an_address(details, asked):
    typed = " ".join(NASTY)
    for box in ("name", "address", "how_to_pay", "estimate_note", "bill_note"):
        setattr(details, box, typed)
    others = {"customer": typed, "number": typed, "file_name": typed}

    file = render_pdf(
        SAMPLE, sample_context(details, {typed: 2}, **others), letterhead_files(details)
    )

    assert file.startswith(b"%PDF-")
    logo = reverse("users:logo", args=[details.pk])
    assert {address.removeprefix(ORIGIN) for address in asked} == {
        "/static/css/tokens.css",
        "/static/css/base.css",
        "/static/css/paper.css",
        "/static/fonts/anek-malayalam/latin.woff2",
        "/static/fonts/bill-sans/regular.woff2",
        "/static/fonts/bill-sans/bold.woff2",
        logo,
    }
    assert all(address.startswith(f"{ORIGIN}/") for address in asked)


@pytest.mark.parametrize("address", ["https://example.com/a.png", "file:///etc/passwd", "/users/"])
def test_paper_9_a_paper_that_names_another_address_is_not_made(tmp_path, asked, address):
    """A second guard, for a mistake in a template: the PDF stops, and nothing is opened."""
    settings.TEMPLATES[0]["DIRS"].append(tmp_path)
    Path(tmp_path, "wrong.html").write_text(f'<img src="{address}">', encoding="utf-8")

    with pytest.raises(RuntimeError, match="wrong.html was not made"):
        render_pdf("wrong.html", {"file_name": "Wrong"})


def test_paper_9_the_logo_comes_from_the_database_and_not_from_its_address(details, asked):
    """Its address in the paper is a page of the site, for the screen. The file never asks for that
    page: with nothing given, it is not made."""
    context = sample_context(details)

    with pytest.raises(RuntimeError, match="logo"):
        render_pdf(SAMPLE, context)

    ((address, (body, kind)),) = letterhead_files(details).items()
    assert address == reverse("users:logo", args=[details.pk])
    assert (body, kind) == (bytes(details.logo), "image/png")


@pytest.mark.django_db
def test_a_paper_that_is_not_made_gives_the_error_page_and_is_reported(client, monkeypatch):
    member = MembershipFactory(owner=True)
    BusinessDetailsFactory(business=member.business)
    client.force_login(member.user)
    client.raise_request_exception = False
    monkeypatch.setattr("sample_paper.letterhead_files", lambda details: {})

    answer = client.get(reverse("sample_pdf"))

    assert answer.status_code == 500
    assert "500.html" in [template.name for template in answer.templates]
    # What Django told whoever listens for errors.
    assert answer.exc_info[0] is RuntimeError


@pytest.mark.django_db
def test_paper_8_no_business_gets_the_logo_of_another():
    details, other = BusinessDetailsFactory(), BusinessDetailsFactory()

    with pytest.raises(Http404):
        logo_bytes(other.business, details.pk)


# ---------------------------------------------------------------------------
# What making a file leaves behind


def test_only_one_pdf_is_made_at_a_time(details, monkeypatch):
    """From the first page laid out until the last byte is written: both use the shared fonts."""
    held = {}

    class Document:
        def write_pdf(self):
            held["writing"] = pdf.ONE_AT_A_TIME.locked()

    def lay_out_and_look(*args):
        held["laying out"] = pdf.ONE_AT_A_TIME.locked()
        return Document()

    monkeypatch.setattr(pdf, "lay_out", lay_out_and_look)
    render_pdf(SAMPLE, sample_context(details))

    assert held == {"laying out": True, "writing": True}
    assert not pdf.ONE_AT_A_TIME.locked()


def test_a_paper_asks_for_no_font_feature_because_each_one_keeps_memory(details):
    """With any font feature, WeasyPrint makes a list in Pango for each piece of text and never
    gives it back: about 0.15 MB for a paper of 60 lines, until the site is stopped for its memory.
    The figures of the paper's font are all of one width without one."""
    css = Path(settings.BASE_DIR, "static/css/paper.css").read_text(encoding="utf-8")
    assert re.findall(r"font-(?:variant|feature|kerning|language)[\w-]*\s*:", css) == []

    # Nor does any come from the other stylesheets, or with the font itself.
    pdf._fonts.cache_clear()
    laid_out(details)
    assert pdf._fonts().font_features == {}


def test_paper_2_the_figures_of_the_papers_font_are_all_of_one_width():
    for weight in ("regular", "bold"):
        font = TTFont(Path(settings.BASE_DIR, f"static/fonts/bill-sans/{weight}.woff2"))
        letters, widths = font.getBestCmap(), font["hmtx"]

        assert len({widths[letters[ord(figure)]][0] for figure in "0123456789"}) == 1


def test_stock_17_a_cut_photo_is_still_refused_after_a_pdf(details):
    from PIL import ImageFile

    ImageFile.LOAD_TRUNCATED_IMAGES = True
    laid_out(details)

    assert ImageFile.LOAD_TRUNCATED_IMAGES is False


def test_the_fonts_take_their_folder_with_them_at_the_end(details):
    laid_out(details)
    folder = Path(pdf._fonts()._folder)
    assert folder.is_dir()

    # What the end of the process does.
    pdf._fonts.cache_clear()
    gc.collect()

    assert not folder.exists()
