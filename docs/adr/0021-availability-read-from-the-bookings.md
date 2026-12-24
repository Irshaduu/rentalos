# 0021: Availability is read from the bookings, and an upper app adds its part through a source

**Status:** Proposed (2026-12-23). The bookings, and the missing and broken
pieces, are sources of holds. Every save meets at the items, and the cards of
the godown come to a booking's page through their list. Accepted when the
balance comes through its list too.

## Context

- ADR-0013 decided that a booking holds its pieces by time. This ADR
  decides where the holds are read from, and how two saves meet at a lock
  (`docs/ARCHITECTURE.md`, open decision 5). The rules:
  `docs/rules/availability.md`.
- Three things make a piece unavailable: a booking that is Booked or Out
  (`bookings`), and a missing or a broken piece (`godown`, one row above).
  The pages and services that ask are in `stock` (the item box, a count
  change) and in `bookings` (every save). An app never imports one above it
  (ADR-0007).
- The first idea was a table of holds in a low app, written by the services
  above it. It copies what the bookings already say, so each change of a
  booking, an Out or a return must also change its holds. One forgotten
  place makes availability wrong, which is the one thing it may never be.
- `CONTRIBUTING.md` says it already: what is available is worked out from its
  rows when it is read, and stored only when measured slowness needs it.
- Roles have the same shape of problem: each app adds its own permissions to
  one list from its `ready()`, so `users` never imports an app above it
  (ADR-0020).
- One business has some hundreds of open bookings at most, with 10 to 20
  lines each. That is a few thousand small rows, read with one query for each
  source.

## Decision

- **Nothing about availability is stored.** A hold is worked out from the
  booking's own lines, status and times, or from a missing row.
- **`stock` owns the question, the apps above own the answers.**
  `apps/stock/holds.py` has the `Hold` (which item, how many pieces, from
  when, until when, why, and the booking's key, number, customer, event and
  expected back time, because `stock` cannot read a booking) and a list of
  sources (`Sources`, `apps/core/sources.py`). The expected back time stands
  beside the end of the hold, because the hold of a late load has no end.
  `bookings` and `godown` each add one function from their `ready()`. It
  takes the business, the branch and the items, and gives back holds with one
  query.
- **`apps/stock/availability.py` works out the rest** with plain functions
  that need no database: the busiest moment of a stretch, what is free, a
  day, the next weeks. So the hard part is tested on its own, fast.
- **The same kind of list serves three more places.** The booking page shows
  cards of the apps above it (the missing pieces from `godown`, the money
  from `bills`), a cancel says what was paid (`paid_sources`), and the lists
  show a booking's balance. Each is one small list in the lower app, filled
  from `ready()`. A source that hands down something to show, like a card,
  checks the permission itself. One that hands down plain amounts leaves that
  to whoever asks, who looks before asking.
- **A source only reads.** It is called by name, in one place, and changes
  nothing, so the flow stays visible. It is not a signal.
- **The lock is on the items.** Every service that changes what holds pieces,
  or how many there are, locks the item rows it needs first, in the order of
  their keys (`lock_items` in `stock`), and only then looks. The second of
  two saves waits, and then sees what the first one took.
- **Every lock is `select_for_update(no_key=True)`.** Two saves still wait for
  each other, but saving a line that only links to a locked row does not. A
  plain lock also blocks the check PostgreSQL makes for each link: an
  estimate's lines are saved in no fixed order, and it and a booking then
  stopped each other. Tried on PostgreSQL 18 on 2026-12-23: the plain lock
  ended in a deadlock, this one saved both. A test reads the code for it.
- **One order of locks for the whole system,** so two saves never wait for each
  other: customers by key, the booking counter, bookings by key, venues by key,
  the final bill, missing rows by key, items by key, the bill counter. It is a
  rule in `CONTRIBUTING.md`.

## Consequences

- Availability cannot disagree with the bookings, because it is the bookings.
- A reader finds what holds pieces in one file, and who adds to it in each
  app's `apps.py`.
- Each question costs one query for the items, one for their counts, and one
  for each source, however many bookings there are. A test holds that number.
- If it is ever measured to be slow, a table of holds can be added behind the
  same function, with a test that it equals what the bookings say.
