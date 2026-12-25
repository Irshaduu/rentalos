"""The page Accounts, the page All payments and the file of a month (docs/SCREENS.md). They only
show."""

import uuid
from datetime import timedelta

from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_safe

from apps.bills import accounts as reads
from apps.bills.selectors import received_between
from apps.bills.views import FROM_ACCOUNTS
from apps.core.days import month_away, month_named
from apps.users.decorators import page

SEE_ACCOUNTS = "bills.see_accounts"


@page(SEE_ACCOUNTS)
@require_safe
def accounts(request):
    """The money work that waits, in the order to do it (BILL-24)."""
    now = timezone.now()
    shown = reads.accounts_page(request.business, request.branch, now=now)
    context = {
        "shown": shown,
        "today": timezone.localdate(now),
        # Each box gets a key of its own, and leads back to this page.
        "to_give_back": [(one, uuid.uuid7()) for one in shown.to_give_back],
        "from_accounts": FROM_ACCOUNTS,
    }
    return render(request, "bills/accounts.html", context)


@page(SEE_ACCOUNTS)
@require_safe
def payments(request):
    """The payments of one month (BILL-25). Its address keeps the month."""
    month, first, last = _month_asked(request)
    before, after = month_away(month, -1), month_away(month, 1)
    context = {
        "month": month,
        # The same sum as on the Overview (OVER-3).
        "came_in": received_between(
            request.business, request.branch, month, after - timedelta(days=1)
        ),
        "listed": reads.payments_of_month(request.business, request.branch, month),
        "month_before": _address(before, last) if before >= first else "",
        "month_after": _address(after, last) if after <= last else "",
        # With ?download, somebody who was signed out meanwhile comes back to this page.
        "file_address": f"{reverse('bills:payments_file')}?month={month:%Y-%m}&download",
    }
    return render(request, "bills/payments.html", context)


def _month_asked(request):
    """The month in the address, or the nearest one from the first with a payment to this one."""
    last = timezone.localdate().replace(day=1)
    first = reads.first_month(request.business, request.branch) or last
    asked = month_named(request.GET.get("month", "")) or last
    return min(max(asked, first), last), first, last


def _address(month, this_month):
    address = reverse("bills:payments")
    return address if month == this_month else f"{address}?month={month:%Y-%m}"


@page(SEE_ACCOUNTS)
@require_safe
def payments_file(request):
    """The same month as a file for a spreadsheet."""
    month, _first, _last = _month_asked(request)
    written = reads.month_as_csv(request.business, request.branch, month)
    answer = HttpResponse(written, content_type="text/csv; charset=utf-8")
    # In plain letters whatever the language of the page, as the papers are (PAPER-7), and with no
    # space, which Safari would write as another sign.
    answer["Content-Disposition"] = content_disposition_header(True, f"payments-{month:%Y-%m}.csv")
    return answer
