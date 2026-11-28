# 0018: JavaScript unit tests with Node's own test runner

**Status:** Accepted (2026-11-28)

## Context

- ADR-0011: small plain JavaScript modules in static files, only for what
  happens in the browser alone, with no business rules and no build step.
- The plan sets up JavaScript unit tests with the first module. The first
  module is the busy button, `static/js/busy.js`: after the first tap a
  form sends nothing more (`docs/DESIGN.md`, Weak signal).
- The developer's earlier project tests its modules with Node's own test
  runner, `node:test` with `node:assert`: no npm, no `package.json`, no
  `node_modules`. Its tests sit outside the static folder, so a test file is
  never sent to a browser.
- Node 24.19.0 is on the laptop (checked 2026-11-28). Node 24 is a long
  term support line, and its test runner is built in.
- A test library such as Jest or Vitest comes from npm: a `package.json`, a
  lock file, a `node_modules` folder with many packages, and a second
  dependency audit.

## Decision

- **JavaScript unit tests use Node's own test runner,** `node:test` with
  `node:assert`. No npm, no `package.json`, no test library.
- **Modules are ES modules in `static/js/`** (or an app's own static
  folder). Their rules are plain functions that need no page; a module
  touches the page only in a browser.
- **Tests live in `tests/js/<module>.test.js`,** outside `static/`, so a
  test file is never served.
- What needs a real page (a tap, a box opening) is tested by the browser
  tests, before Release 1 closes (`docs/PLAN.md`, step 8).
- **CI runs them in the Tests job,** so the four required checks stay the
  same. Node there is pinned to the laptop's version, through
  `actions/setup-node` pinned to a commit ID (ADR-0006).
- Node is a tool for tests, like uv. The app never needs Node to run.

## Consequences

- Nothing to install or audit beyond Node itself.
- One command runs them: `node --test "tests/js/*.test.js"`.
- Only plain functions are tested here; a module's page work waits for the
  browser tests.
- With no `package.json`, Node decides from the file itself that it is an
  ES module, with no warning in Node 24 (checked 2026-11-28).
- Node on the laptop and in CI is updated by hand, together, with the
  monthly updates.
