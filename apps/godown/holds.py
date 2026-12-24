"""What the missing and broken pieces hold: the source this app adds to stock's list (ADR-0021).

Worked out from the rows of the return checks each time it is read, and stored nowhere (AVAIL-7).
"""

from apps.godown.selectors import all_gone
from apps.stock.holds import Hold, HoldKind


def gone_holds(business, branch, items, now):
    """Missing and broken pieces are held with no end, until they are recovered or charged
    (AVAIL-6). A borrowed one was never stock, so it holds nothing (BORROW-2)."""
    return [
        Hold(
            item=one.row.line.item_id,
            pieces=one.pieces,
            starts=one.row.count.made_at,
            ends=None,
            kind=HoldKind(one.kind),
            booking=one.booking.pk,
            number=one.booking.number,
            customer=one.booking.customer.name,
            event=one.booking.event,
            back_at=one.booking.back_at,
        )
        for one in all_gone(business, branch, line__item__in=items)
    ]
