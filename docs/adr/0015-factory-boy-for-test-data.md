# 0015: Test data from factory-boy

**Status:** Accepted (2026-11-28)

## Context

- `CONTRIBUTING.md` asks for factories, not hand-made fixtures: each test
  makes the records it needs, and says only the values it cares about.
- The leak test (ADR-0014) makes a record of every business model in two
  businesses, so every business model needs a factory that the test can
  find by its name.
- Two ways were compared:
  - **factory-boy:** the common library for this in Django projects. A
    factory also makes the records it links to (a branch makes its
    business), and can build a record without saving it. The developer's
    earlier project uses it on Django 6.1 and Python 3.14. It brings
    Faker, a library of made-up names and numbers.
  - **Plain functions of our own:** no new library, but each one would
    write again what factory-boy already does (linked records, unsaved
    records, numbered names), and the next developer would have to learn
    them.
- factory-boy's newest release, 3.3.3, is from February 2025.

## Decision

- **factory-boy 3.3.3, for tests only:** the `dev` group in
  `pyproject.toml`, so it never reaches the server. `uv.lock` holds its
  exact version and Faker's, each out for at least a week.
- **Each app keeps its factories in `tests/factories.py`,** one per
  model, named after it (`BranchFactory` for `Branch`), so the leak test
  finds them.
- **A factory makes a record like a real one:** a business comes with its
  first branch. Names are plainly made up, like "Business 1", never a real
  name or phone number.

## Consequences

- One more library in the tests, updated monthly with the others and
  checked by the dependency audit in CI.
- A test says only what matters to it; its factory fills in the rest.
- If factory-boy stops being kept up, a factory is a small class of its
  own, so the factories can be replaced app by app.
