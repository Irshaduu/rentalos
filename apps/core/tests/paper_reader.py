"""Reads the pages of a paper's PDF, as lay_out() gives them (apps/core/pdf.py), for the tests of
every paper."""

from apps.core.pdf import lay_out

#: Millimetres and points in one of the PDF tool's pixels, 96 to the inch.
MM, POINT = 25.4 / 96, 72 / 96


def pages_of(paper, context, files=None):
    """The document of a paper, written too, so it knows the fonts it used."""
    document = lay_out(paper, context, files)
    document.write_pdf()
    return document


def boxes(page, kind):
    return [box for box in page._page_box.descendants() if type(box).__name__ == kind]


def rows(page):
    """What each table row of this page is: the names of the columns, a group, a line or a total."""
    names = {"paper__group": "group", "paper__total": "total"}
    found = []
    for box in boxes(page, "TableRowBox"):
        in_head = box.element.find("th[@scope='col']") is not None
        found.append("head" if in_head else names.get(box.element.get("class"), "line"))
    return found


def words_in(part):
    """The words printed in one part of a page, like a cell."""
    return "".join(box.text for box in part.descendants() if type(box).__name__ == "TextBox")


def cells(page):
    """What stands in each cell of this page's tables, row by row."""
    return [words_in(cell) for cell in boxes(page, "TableCellBox")]


def foot(page):
    """The two texts at the foot of a page."""
    return [
        words_in(margin)
        for margin in boxes(page, "MarginBox")
        if margin.at_keyword in ("@bottom-left", "@bottom-right")
    ]
