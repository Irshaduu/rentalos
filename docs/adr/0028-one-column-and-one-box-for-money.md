# 0028: Money: one column and one box for every amount

**Status:** Accepted (2026-12-23)

## Context

- Every rupee must be right (`docs/ARCHITECTURE.md`; `docs/rules/bills.md`,
  BILL-1). The first amounts are an item's rent and purchase price, and many
  more follow.
- Measured on Django 6.1 and PostgreSQL 18 in the developer's earlier project.
  The tests here hold the first three again:
  - PostgreSQL rounds a third decimal with no error: 2950.555 is saved as
    2950.56. It also calls NaN above zero, so a check alone lets it in.
  - Python reads `2_95` as 295 and `1e3` as 1000.
  - A box that was never sent, and a box left empty, both give a service
    None. So a saved price could be wiped with no error.
  - A field can carry its own check (`db_check()`), but when the column
    changes later Django never asks for it again, and PostgreSQL keeps the
    old rule.
- A number box sends an empty value for `2,950`, and the mouse wheel can
  change it.

## Decision

- **One column, `MoneyField`** (`apps/core/money.py`), always numeric(12, 2).
- **Two kinds.** `MoneyField()` is money that moved, like a payment: above
  zero. `MoneyField(allow_zero=True)` is a charge: zero is fine. The strict
  one is the default, so forgetting is safe. The round-off, which can be
  minus, gets its kind with the final bill that needs it.
- **Three guards, one rule:** the model refuses in plain words; every save of
  a plain amount runs the same rules, even with no `full_clean()`; and a check
  in the model's `Meta` makes PostgreSQL refuse it too.
- **A float or a third decimal is refused at save, never rounded.** It raises
  `TypeError` or `ValueError`: what a person typed was checked long before,
  so here it is a programmer's mistake. A calculation rounds on purpose first.
- **One box, `MoneyFormField`,** a text box with a number keypad. It takes
  digits, one point and nothing else. A comma is refused, never removed,
  because a slip like `2,95` would become 295.
- **Empty means 0 only on a column that cannot be empty.** On one that may be,
  like a purchase price, empty means not known yet.
- **A box never sent refuses the whole form,** so nothing is wiped.
- **A count of pieces gets a box of its own, as strict:** `PiecesFormField`
  (`apps/core/pieces.py`), whole numbers only.
- **A test walks every column and every form** (`tests/test_money.py`), and
  says what is missing.

## Consequences

- A new money column is one field and one line in `Meta`.
- Every migration with money names `apps.core.money.MoneyField`, so the class
  never moves.
- An expression, like `F("amount") * 2`, goes straight to PostgreSQL. Its
  check still guards zero and negative, but a third decimal would be rounded,
  so the calculation rounds first.
- PostgreSQL works out no money column by itself: a total is worked out when
  it is read (`CONTRIBUTING.md`).
