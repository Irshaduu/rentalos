# 0024: Money is only added to: corrected payments, a frozen final bill, and no general history

**Status:** Proposed (2026-12-23). Payments and their corrections are built.
Accepted when the final bill and its cancel are too.

## Context

- "Correct money: every rupee traceable to the record that moved it"
  (`docs/ARCHITECTURE.md`). A payment is sometimes typed wrong, a cheque
  comes back, a bill was made too early (`docs/rules/bills.md`).
- Open decision 7 asked whether a change to money keeps a frozen copy of what
  changed.
- The developer's earlier project changes a payment in place, and keeps a
  copy of the old figures in a history table for the whole system. It needs
  its own app, an edit window, and a page to read it.
- Here a final bill is made first and paid in parts later, so the bill cannot
  read its total from its payments. An item's name and price change after a
  bill is made, and a cancelled bill's booking opens again.

## Decision

- **A row about money is never changed in place, and never deleted.**
  - A **payment** that is wrong is marked as corrected, with who, when and
    why. The right one is a new row that knows which save corrected it.
  - A **final bill** that is wrong is cancelled, with a reason, and keeps its
    number. A new bill takes the next one.
  - Money **given back**, **kept** after a cancel, or **moved** to another
    booking is a row of its own kind.
- **The final bill keeps its own lines:** the words, the pieces, the price of
  one and the amount, as they were printed. Its total is their sum, less the
  discount, plus or minus the round-off, worked out when it is read.
- **The balance is worked out from the rows** each time, never stored.
- **Each kind of change has its own rows, so there is no general history
  app:** status changes and booking changes in `bookings`, count changes,
  price changes and name changes in `stock`, corrections on the payment, the
  cancel on the bill, each save of the business's details in `users`.
- **Rows that are written once** (a status change, a count change, a price
  change, a line of a bill) come from one base that refuses to be updated or
  deleted (`WrittenOnce`, `apps/businesses/models.py`).
- **Every query on bills and payments says which it reads:** those that
  count, or the cancelled and corrected ones too, and why. A test reads the
  code for it, as it does for the business (ADR-0014).

## Consequences

- The whole story of a booking's money can be read from its rows, in order.
- A mistake costs one more row, never a lost one.
- Every sum must leave out the marked rows. That is why a test reads every
  query.
- Extra charges typed before the bill is made keep no history: nothing is
  final yet, and the bill freezes them.
