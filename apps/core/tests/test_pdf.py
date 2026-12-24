"""What a paper's PDF may read (apps/core/pdf.py, ADR-0023). The PDFs themselves are made in
tests/test_papers.py, where a small paper has the parts that every paper shares."""

import pytest

from apps.core.pdf import ORIGIN, own_files_only, static_file

ONLY_ITS_OWN = "reads only its own files"


@pytest.mark.parametrize(
    "name", ["css/tokens.css", "css/paper.css", "fonts/bill-sans/regular.woff2"]
)
def test_paper_9_a_pdf_reads_our_stylesheets_and_fonts(settings, name):
    assert static_file(f"{ORIGIN}/static/{name}") == settings.BASE_DIR / "static" / name


@pytest.mark.parametrize(
    "address",
    [
        "file:///C:/Windows/win.ini",
        "file:///etc/passwd",
        "data:text/css,body{color:red}",
        "https://example.com/static/css/tokens.css",
        # Our own files too, when another site is asked for them.
        "https://paper.invalid/static/css/tokens.css",
        "http://paper.invalid.example.com/static/css/tokens.css",
        "http://paper.invalid@example.com/static/css/tokens.css",
        "//example.com/static/css/tokens.css",
        # Ways out of the static files.
        f"{ORIGIN}/static/../config/settings/base.py",
        f"{ORIGIN}/static/css/../../design/lab/system/lab.css",
        f"{ORIGIN}/static/css/..%2F..%2Fdesign/lab/system/lab.css",
        f"{ORIGIN}/static/css\\..\\..\\design\\lab\\system\\lab.css",
        f"{ORIGIN}/static//etc/fonts/a.css",
        f"{ORIGIN}/static/C:/Windows/a.css",
        # Another kind of file, one that is not there, and a page of the site.
        f"{ORIGIN}/static/js/busy.js",
        f"{ORIGIN}/static/css/no-such-file.css",
        f"{ORIGIN}/static/css/tokens.css?x=1",
        f"{ORIGIN}/users/",
    ],
)
def test_paper_9_a_pdf_refuses_every_other_address(address):
    assert static_file(address) is None
    with pytest.raises(ValueError, match=ONLY_ITS_OWN):
        own_files_only().fetch(address)


def test_paper_9_a_picture_is_read_only_when_its_page_gave_it():
    address = "/business-details/1/logo/"
    with pytest.raises(ValueError, match=ONLY_ITS_OWN):
        own_files_only().fetch(ORIGIN + address)

    reader = own_files_only({address: (b"a picture", "image/png")})
    answer = reader.fetch(ORIGIN + address)

    assert (answer.read(), answer.content_type) == (b"a picture", "image/png")
    for other in (f"https://example.com{address}", f"{ORIGIN}{address}?x=1"):
        with pytest.raises(ValueError, match=ONLY_ITS_OWN):
            reader.fetch(other)
