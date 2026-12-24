# Rules: businesses

The rules of Business, branch and godown (`docs/MODULES.md`): every record
belongs to one business, and most also to a branch, so no data crosses from
one business to another. Built in step 1 (`docs/PLAN.md`). Why: ADR-0012,
and ADR-0014 for how. Words: `docs/GLOSSARY.md`.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.

## Where a record belongs

- **BUS-1** Every business record belongs to one business. The user is the
  exception: one person can belong to several businesses, each through a
  membership (ROLE-2). A user's sign-in codes belong to the user, so they
  are outside every business too (ADR-0019).
- **BUS-2** A record that belongs to a branch knows its branch from the day
  it is made, so a second branch never changes a saved record. A record
  shared by the whole business, like an item or a customer, sits on a
  short list in the code, with its reason.
- **BUS-3** A godown belongs to one branch of its business. When a new
  place is a godown, a branch or a second business: ADR-0012.

## Nothing crosses to another business

- **BUS-4** A link from one business record to another stays inside its
  business, and a link between two records of a branch inside that branch:
  PostgreSQL refuses any other. The check before saving says so first, in
  plain words.
- **BUS-5** Every query is given its business by hand, and a query on a
  record with a branch is given its branch too. Never a hidden "current
  business". A query that truly cannot says why, on the line above.
- **BUS-6** A query for one business returns only that business's records,
  and a query for one branch only that branch's. A test covers every
  model. A person's pages work in the branch of their membership (ADR-0020).

## Names and deleting

- **BUS-7** A branch's name is used once in its business, and a godown's
  once in its branch, whatever the case of its letters, and whatever the
  spaces at its ends.
- **BUS-8** A business, a branch or a godown is never deleted while a
  record belongs to it.

## On screen

- **BUS-9** Nobody sees the name of a branch or a godown, or chooses one,
  until a second one exists. The plain word may stand on a screen, as in "in
  the godown now".
