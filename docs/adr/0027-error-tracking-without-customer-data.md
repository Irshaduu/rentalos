# 0027: Errors and uptime: told at once, with no customer data

**Status:** Proposed (2026-12-23). Accepted when it runs on staging.

## Context

- "Stable" is the client's second rule. The developer must hear about an
  error before the client calls.
- An error report can carry the page's data: a customer's name and phone in a
  variable, a form, or a searched word in an address.
- Tested on 2026-12-23 with sentry-sdk 3.1.0 on Django 6.1.4: with its own
  defaults, a made-up name, phone, form, search and cookie all left the
  machine. With every data option off and one small function that empties the
  rest, none did.

## Decision

- **Sentry's free plan,** through `sentry-sdk` at an exact version. It starts
  only where its address is set, so the laptop and the tests send nothing.
- **Every data option is off, and one function removes the rest:** the
  message, the request, the person. What is left is where the code broke.
- **A test in the repo proves it:** a page fails with a made-up name, phone
  and form, and none of them is in what would be sent. So an update of the
  library can never open it again quietly.
- **An uptime monitor asks `/health/`** every few minutes and tells the
  developer's phone.
- **Our own logs follow the same rule:** a record's key, never a name, a
  phone number, an email or a code.

## Consequences

- A report says where, not whose. To repeat an error, the developer asks the
  person who met it.
- One more package on the server, and two free accounts to make.
