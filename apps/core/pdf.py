"""A paper as one PDF file, made by the server (ADR-0023, docs/rules/papers.md).

WeasyPrint turns the paper's own template, the one its page shows, into A4 pages (PAPER-1). So a
paper is the same on every phone, laptop and printer. WeasyPrint is imported only when a PDF is
made: a process that makes none, like a migration, needs no Pango and holds less memory.

A tool with no business rule: what a paper shows, and to whom, is in the app of that paper.
"""

import atexit
import functools
import importlib
from pathlib import Path, PurePosixPath
from threading import Lock
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.exceptions import SuspiciousFileOperation
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils._os import safe_join
from django.utils.http import content_disposition_header

#: The site's address, as the PDF tool sees it. No name that ends in .invalid ever exists
#: (RFC 2606), and our own code answers for this one, so nothing is asked of any network.
ORIGIN = "http://paper.invalid"

#: What a PDF reads from the disk: stylesheets and fonts.
FILE_KINDS = {".css": "text/css", ".woff2": "font/woff2"}

#: One PDF at a time in each process. They share one set of fonts, which is not safe for two.
ONE_AT_A_TIME = Lock()


def pdf_answer(request, paper, context, files=None):
    """The answer of a paper's file: a PDF named by the context's `file_name` (PAPER-7). It opens in
    the browser, which prints it at its true size, or is saved when its address ends in ?download
    (PAPER-6). A link with a download attribute would save the sign-in page under the paper's name,
    when the person was signed out."""
    answer = HttpResponse(render_pdf(paper, context, files), content_type="application/pdf")
    answer["Content-Disposition"] = content_disposition_header(
        is_download(request), f"{context['file_name']}.pdf"
    )
    return answer


def is_download(request):
    """Whether this asks for a file to save. The browser then stays on the page it was on."""
    return "download" in request.GET


def was_tapped(request):
    """Whether a person asked for this file with a tap on Download or Print, for a paper that keeps
    when it was sent. A phone also asks for the file by itself, as the page opens, so that it is
    ready for Share (static/js/paper.js): that ask is no tap."""
    return is_download(request) or "print" in request.GET


def render_pdf(paper, context, files=None):
    """The PDF of a paper, from the paper's template and what it shows.

    `files` is what it reads besides our stylesheets and fonts, like the logo: each address of this
    site that the paper names, with the bytes and their kind. The page gives them, from the
    database. Nothing is read because an address says so (PAPER-9).
    """
    from weasyprint.urls import FatalURLFetchingError

    try:
        with ONE_AT_A_TIME:
            return lay_out(paper, context, files).write_pdf()
    except FatalURLFetchingError as error:
        # No ordinary exception, so it would go past Django: no error page, and nothing in the log.
        raise RuntimeError(f"The paper {paper} was not made. {error}") from error


def lay_out(paper, context, files=None):
    """The paper in its pages, before it is written: WeasyPrint's own document, which the tests
    read. Only one at a time, as in render_pdf()."""
    from PIL import ImageFile
    from weasyprint import HTML

    # WeasyPrint lets Pillow open a cut picture, for the whole process, when this part of it is
    # first imported. A photo a person sends must be whole (STOCK-17), so it is turned off again.
    importlib.import_module("weasyprint.images")
    ImageFile.LOAD_TRUNCATED_IMAGES = False

    # With no request: a paper never depends on who looks at it.
    html = render_to_string("paper.html", {**context, "paper": paper})
    document = HTML(string=html, base_url=f"{ORIGIN}/", url_fetcher=own_files_only(files))
    return document.render(font_config=_fonts())


@functools.cache
def _fonts():
    """WeasyPrint's set of fonts, kept for the whole process, so each font file is unpacked once and
    not for every PDF."""
    from weasyprint.text.fonts import FontConfiguration

    return FontConfiguration()


# Lets the fonts go when the process ends, so they take their temporary folder with them. Left to
# the very end, Python has already emptied what they need, and the folder would stay after every
# restart.
atexit.register(_fonts.cache_clear)


def own_files_only(files=None):
    """What reads the files of one PDF. A file it refuses stops the PDF, so no paper is ever made
    without its stylesheet, its font or its logo."""
    return _own_files_only_class()(files, fail_on_errors=True)


@functools.cache
def _own_files_only_class():
    """Made when first used, so this module needs no WeasyPrint."""
    from weasyprint.urls import URLFetcher, URLFetcherResponse

    class OwnFilesOnly(URLFetcher):
        """Reads our stylesheets and fonts from the disk, and the rest from what the page gave it.
        It never asks WeasyPrint's own reader, which opens any address (PAPER-9)."""

        def __init__(self, files=None, **options):
            super().__init__(**options)
            self.files = {f"{ORIGIN}{address}": file for address, file in (files or {}).items()}

        def fetch(self, url, headers=None):
            if url in self.files:
                body, kind = self.files[url]
            elif path := static_file(url):
                body, kind = path.read_bytes(), FILE_KINDS[path.suffix]
            else:
                raise ValueError(f"A paper reads only its own files, not {url}")
            return URLFetcherResponse(url, body, {"Content-Type": kind})

    return OwnFilesOnly


def static_file(url):
    """The file on the disk behind the address of one of our stylesheets or fonts. None for every
    other address: another site, a query, a way out of the static files, or another kind of file."""
    parts = urlsplit(url)
    prefix = "/" + settings.STATIC_URL.lstrip("/")
    if f"{parts.scheme}://{parts.netloc}" != ORIGIN or parts.query or parts.fragment:
        return None
    if not parts.path.startswith(prefix):
        return None
    name = PurePosixPath(parts.path.removeprefix(prefix))
    if ".." in name.parts or "\\" in str(name) or name.suffix not in FILE_KINDS:
        return None
    try:
        # On a server the names carry a hash, and only the collected files have those names.
        if settings.STATIC_ROOT:
            collected = Path(safe_join(settings.STATIC_ROOT, str(name)))
            return collected if collected.is_file() else None
        found = finders.find(str(name))
    except SuspiciousFileOperation:
        return None
    return Path(found) if found else None
