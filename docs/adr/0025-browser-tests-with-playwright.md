# 0025: Browser tests with Playwright, in Chrome's and Safari's engines

**Status:** Accepted (2026-12-24)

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
- **The tests run in today's engines only.** The old ones were tried once, on 2026-12-25, on
  GitHub's machines with older releases of Playwright: Safari's engine 15.4 to 26.0, Chrome 106 to
  128 and Firefox 128, one whole booking in each and pictures of every main page. That found what no
  test in a new engine can see. `tests/e2e/test_old_browsers.py` keeps it, by taking away what an
  old engine does not have. Try the old ones again after a big change of the styles, or an update of
  htmx.
