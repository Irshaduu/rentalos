# 0014: The business base: the business passed by hand, links kept inside one business

**Status:** Accepted (2026-11-28)

## Context

- ADR-0012 decided that every business record belongs to one business, and
  most also to a branch, from the first business record. This ADR decides
  how (`docs/ARCHITECTURE.md`, open decision 1). The rules:
  `docs/rules/businesses.md`.
- The first business will probably run on its own server, with only its
  own data in the database. Later, other businesses may share one.
- Every query has to know its business. Three ways were compared:
  - **By hand:** each request finds its business once, and every selector
    and service takes it as an argument. The flow is visible, and works the
    same in pages, commands and tests. A developer can forget the filter,
    so tests have to catch it.
  - **A hidden current business,** with a manager that filters by itself:
    harder to forget in a page, but the flow is hidden, it breaks in
    commands, and the admin and Django's own code still need a manager that
    does not filter.
  - **PostgreSQL row-level security now:** the database refuses another
    business's rows even when the code forgets. It needs a second database
    user, a transaction for every request, rules written in raw SQL, and a
    way around them for migrations and the admin. On a server with one
    business it guards nothing.
- A record can link to another business's record by mistake: a booking of
  business A pointing at a customer of business B. Django 6.1 cannot make a
  two-column foreign key from `models.py`: its `ForeignObject` makes no
  database constraint. A constraint class of our own can.
- The developer's earlier project built and tested this on Django 6.1 and
  PostgreSQL 18. It is adapted here, and its tests run again on this
  system.

## Decision

- **The business is passed by hand.** Every selector and service takes the
  business as its first argument. Queries start with
  `Model.objects.for_business(business)`, which refuses anything but a
  `Business`, and a query on a record with a branch goes on with
  `.for_branch(branch)`. No thread-locals, and no manager that filters by
  itself. How a request finds its business comes with the memberships
  (users and roles, step 1).
- **Every business model builds on `BusinessModel`**
  (`apps/businesses/models.py`): `core`'s base model, a required business
  link, and a unique (business, id) pair. A test checks every model. Left
  out, each with its reason in that test: the user (one person can belong
  to several businesses) and the business itself.
- **A record with a branch builds on `BranchModel`,** which adds the
  branch link. Every other business model sits on a short list in the
  test, with its reason: the branch itself, and later a record shared by
  the whole business, like an item.
- **A link stays inside its business.** A link to another business record
  carries `SameBusiness` (`apps/businesses/constraints.py`): a two-column
  foreign key from (business, link) to the target's (business, id).
  PostgreSQL checks it at the end of the transaction, like Django's own
  foreign keys; `full_clean()` checks it first, in plain words. A test
  walks every link.
- **Tests that read the code, and leak tests.** One test reads every query
  in `apps/` and fails on one that does not start with `for_business()`,
  unless it says why. One test makes a record of every business model in
  two businesses and checks that each sees only its own; another does the
  same for two branches.
- **A godown is a record of its branch.** A business, a branch or a godown
  is never deleted while a record belongs to it: every link to them
  protects them, and a test walks every link.
- **The Django admin is not scoped.** It is for emergencies only, and none
  of these three records is in it. How a business is set up, with its
  first Owner, is decided with the users and roles.
- **Row-level security comes later,** as a second guard, before a second
  business's data shares a database (ADR-0012).

## Consequences

- The business is an argument of every selector and service: more to
  type, but anyone can follow where it comes from.
- Until row-level security is added, a forgotten `for_business()` is
  caught by the test that reads every query, not by the database. Adding
  it stays small: every table already has the business column.
- The (business, id) index also serves every "this business's records"
  query, so the business link needs no index of its own.
- A model that adds its own constraints must keep `BusinessModel`'s. The
  test fails if it does not.
- `SameBusiness` is our own code to keep right. It is checked at the end of
  the transaction, so a wrong link fails at the save of the whole change,
  not at the line that made it. The check before saving catches it
  earlier.
