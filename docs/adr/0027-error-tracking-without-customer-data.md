# 0027: Errors and uptime: told at once, with no customer data

**Status:** Proposed (2026-12-23). The code is built 2026-12-24. Accepted when
it runs on staging.

## Context

- "Stable" is the client's second rule. The developer must hear about an
  error before the client calls.
- An error report can carry the page's data: a customer's name and phone in a
  variable, a form, or a searched word in an address.
- Tested on 2026-12-23 with sentry-sdk 3.1.0 on Django 6.1.4: with its own
  defaults, a made-up name, phone, form, search and cookie all left the
  machine. With every data option off and one small function that empties the
  rest, none did.
- Looked up again on 2026-12-24: 3.1.0 is the newest finished version, and two
  weeks old.

## Decision

- **Sentry's free plan,** through `sentry-sdk` at an exact version. It starts
  only where its address is set, so the laptop and the tests send nothing.
- **Every data option is off, and one function makes a new report**
  (`config/errors.py`) from a short list of what may go: the kind of each error,
  the lines of code it passed, the page's address as it stands in `urls.py`,
  which server and which version. An error's own words, the request and the
  person are not on the list, and neither is whatever a later version of the
  library adds.
- **An error in the log is told too,** like a code by email that did not go out,
  with which part of the code wrote it and none of its words.
- **The same error is told 3 times a day at most,** and the server's own log keeps
  each one. The free plan takes 5,000 a month: a database that is down, or a
  stranger with one broken request, would use them up, and then a real error is
  told to nobody. A strange request that Django refuses by itself is not told at
  all, because nothing broke.
- **No tracing, no log lines, no counts of visits.** Each one sends more, and
  nobody needs it yet.
- **Tests prove it** (`tests/test_errors.py`): a page breaks with a made-up name,
  phone, amount, code, search and person, and none of them is in what would be
  sent. One more test sends the same with the library alone, and finds them. So
  an update of the library can never open it again quietly.
- **Staging and production are told apart** by `SENTRY_ENVIRONMENT`
  (`render.yaml`).
- **An uptime monitor asks `/health/`** every few minutes and tells the
  developer's phone.
- **Our own logs follow the same rule:** a record's key, never a name, a
  phone number, an email or a code.

## Consequences

- How often an error came is read in the server's log, not at Sentry.
- A report says where, not whose. To repeat an error, the developer asks the
  person who met it.
- One more package on the server, and two free accounts to make.
