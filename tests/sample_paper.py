"""A small paper for the tests of what every paper shares (ADR-0023), with its page and its file, as
a real one has them. The papers themselves are tested in their own apps."""

from decimal import Decimal

from django.shortcuts import render
from django.urls import include, path, reverse

from apps.core.pdf import pdf_answer
from apps.core.text import named_file
from apps.users.decorators import page
from apps.users.selectors import details_of, letterhead_files

SAMPLE = "sample_paper.html"
#: The groups of a paper, and how many lines each has.
SHORT = {"Vessels": 3, "Cloths": 2}


def sample_context(details, groups=SHORT, **others):
    """What the sample shows: these details at its top, and this many lines in each group."""
    lines = {
        group: [
            {"item": f"{group} {number}", "pieces": 1200, "rent": Decimal("17.5"), "amount": 21000}
            for number in range(1, count + 1)
        ]
        for group, count in groups.items()
    }
    context = {
        "details": details,
        "number": "0042, 24 Dec 2025",
        "customer": "Example Events",
        "groups": lines.items(),
        "total": 21000 * sum(groups.values()),
        **others,
    }
    return {"file_name": named_file([context["customer"]], "Sample 0042"), **context}


@page(every_member=True)
def sample_page(request):
    context = sample_context(details_of(request.business))
    context |= {"paper": SAMPLE, "pdf_address": reverse("sample_pdf")}
    return render(request, "sample_paper_page.html", context)


@page(every_member=True)
def sample_pdf(request):
    details = details_of(request.business)
    return pdf_answer(request, SAMPLE, sample_context(details), letterhead_files(details))


urlpatterns = [
    path("sample/", sample_page, name="sample"),
    path("sample/pdf/", sample_pdf, name="sample_pdf"),
    path("", include("config.urls")),
]
