# 0025: Browser tests with Playwright, in Chrome's and Safari's engines

**Status:** Proposed (2026-12-23). Accepted when the first one runs in CI.

## Context

- Some rules hold only in a real browser: a box opens, a second tap sends
  nothing, with no internet nothing typed is lost, no page scrolls sideways,
  every tap is 44 pixels, every word has enough contrast.
- The client's phones are an iPhone (Safari's engine) and an Android phone.
- The developer's earlier project runs Playwright for Python with
  pytest-playwright: the site runs inside the test, a session is made without
  a password, and one test measures every page of every role by itself.
- Django's own Selenium support needs a driver for each browser and has no
  Safari on Linux or Windows.

## Decision

- **Playwright for Python, with pytest-playwright,** for tests only, at the
  exact versions whose browsers are already on the laptop.
- **They live in `tests/e2e/`,** outside the normal test run, so that one
  stays fast. One command runs them.
- **From the first page with the app's frame,** not at the end: each stage
  adds the flows it builds.
- **Two engines:** the flows run in Chrome's and in Safari's. The measuring
  runs in Chrome's only, because sizes and contrast do not depend on it.
- **One test measures every page for every role** at 320, 375, 768, 900 and
  1280 pixels, light and dark. It finds the pages from the permission matrix,
  so a new page needs no new line.
- **A job of its own in CI,** with a strict time limit on the tests and a
  loose one on the job, because downloads are sometimes slow.

## Consequences

- What was checked by hand on each screen is now checked on every change.
- CI takes longer. The normal tests stay as fast as they are.
- `main` already asks for four checks by name. The fifth joins them when it
  has been steady, by the developer's own change of the ruleset.
- A real iPhone is still tried on staging: an engine is not a phone.
