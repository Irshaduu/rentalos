# Architecture Decision Records

One short file per significant decision: what was decided, why, and what it
costs.

Most of the first decisions were made and tested in the developer's earlier
project, then checked again for this system before they were written here.

| # | Decision | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-python-3-14-and-uv.md) | Python 3.14, managed with uv | Accepted |
| [0003](0003-django-6-1-then-6-2-lts.md) | Django 6.1 now, then 6.2 LTS | Accepted |
| [0004](0004-postgresql-18-on-every-machine.md) | PostgreSQL 18 on every machine; no Docker on the laptop | Accepted |
| [0005](0005-code-checks-and-tests.md) | Code checks and tests: ruff, pre-commit, pytest-django | Accepted |
| [0006](0006-ci-on-github-actions.md) | CI on GitHub Actions | Accepted |
| [0007](0007-apps-in-layers.md) | Apps in layers, with services and selectors, checked by the tests | Accepted |
| [0008](0008-uuid7-primary-keys.md) | Primary keys: UUID7, made by Python, with PostgreSQL as backup | Accepted |
| [0009](0009-translatable-text-from-day-one.md) | Translatable text from day one; Malayalam later | Accepted |
| [0010](0010-plain-css-with-our-own-tokens.md) | Plain CSS with our own tokens; no CSS framework, no build step | Accepted |
| [0011](0011-htmx-for-server-calls.md) | htmx 4 for server calls; small JavaScript modules for the rest | Accepted |
| [0012](0012-ready-for-many-businesses.md) | One codebase, ready for many businesses and branches; SaaS features wait | Accepted |
| [0013](0013-availability-by-time.md) | Availability by time: a booking holds its pieces from loading to back | Accepted |
| [0014](0014-the-business-base.md) | The business base: the business passed by hand, links kept inside one business | Accepted |
| [0015](0015-factory-boy-for-test-data.md) | Test data from factory-boy | Accepted |
| [0016](0016-lucide-icons-kept-in-the-repo.md) | Icons: Lucide, only the icons we use, kept in the repo | Accepted |
| [0017](0017-device-font-with-anek-malayalam-headings.md) | Fonts: the device's own font, and Anek Malayalam for headings | Accepted |
| [0018](0018-javascript-unit-tests-with-node.md) | JavaScript unit tests with Node's own test runner | Accepted |
| [0019](0019-sign-in-with-codes.md) | Sign-in: a code by email for the Owner, a code from the Owner for everyone else | Proposed |
| [0020](0020-roles-and-permissions.md) | Roles: each app lists its permissions, and every page asks for one | Accepted |
| [0021](0021-availability-read-from-the-bookings.md) | Availability is read from the bookings, and an upper app adds its part through a source | Accepted |
| [0022](0022-item-photos-in-postgresql.md) | Item photos: made small on the phone, kept in PostgreSQL | Accepted |
| [0023](0023-papers-made-by-the-server.md) | Papers: one sheet for the screen and its PDF, made by the server | Proposed |
| [0024](0024-money-is-only-added-to.md) | Money is only added to: corrected payments, a frozen final bill, and no general history | Accepted |
| [0025](0025-browser-tests-with-playwright.md) | Browser tests with Playwright, in Chrome's and Safari's engines | Accepted |
| [0026](0026-hosting-on-render-from-a-dockerfile.md) | Hosting: Render in Singapore, from a Dockerfile in the repo | Proposed |
| [0027](0027-error-tracking-without-customer-data.md) | Errors and uptime: told at once, with no customer data | Proposed |
| [0028](0028-one-column-and-one-box-for-money.md) | Money: one column and one box for every amount | Accepted |
| [0029](0029-ci-runs-the-tests-side-by-side.md) | CI runs the tests side by side, with pytest-xdist | Accepted |

## Rules

- Write one when a choice is hard to undo, or someone would ask "why?".
- Numbered in order, never reused. File name: `NNNN-short-title.md`.
- Status: `Proposed`, then `Accepted`. Later: `Superseded by NNNN`.
- An accepted ADR is never rewritten. Only its status line changes; a new ADR
  carries the new decision.
- Add every new ADR to the table above.

## Template

```markdown
# NNNN: Title

**Status:** Proposed (YYYY-MM-DD)

## Context
What forces the decision. Facts, not opinions.

## Decision
What we will do. Short and concrete.

## Consequences
What gets easier, what gets harder, what it costs.
```
