# RentalOS

Runs an event equipment rental business: stock, what is available on every
date, estimates and bookings, the godown's loading and return, final bills
and payments.

> **Status: Release 1 is being built in four stages; stage 1 has begun.**
> Tools, code checks, CI, the safe Django base, the business base, the page
> base (the design system, its lab and the state pages), signing in, the four
> roles, the Users screen, the business details for the papers,
> [Stock](docs/design/stock.md) and the [customers](docs/design/customers.md)
> are in place.
> Every part's rules, every screen's design and every decision are written;
> a made-up business to try it with is next. See [the plan](docs/PLAN.md).

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and PostgreSQL 18
([ADR-0002](docs/adr/0002-python-3-14-and-uv.md),
[ADR-0004](docs/adr/0004-postgresql-18-on-every-machine.md)).

1. `uv sync` installs Python 3.14 and every dependency.
2. Copy `.env.example` to `.env` and fill in the values.
3. Create the PostgreSQL user and database named in `.env`. The user needs
   permission to create databases, for the tests.
4. `uv run python manage.py migrate`
5. `uv run python manage.py set_up_business "Sample Rentals" "Anjali" anjali@example.com`
   makes a business with its categories and its first Owner. An Owner signs in with an email and a
   code sent to it ([ADR-0019](docs/adr/0019-sign-in-with-codes.md)); on your
   own machine that email is printed in the terminal, where `runserver` runs.
6. `uv run python manage.py runserver`, then open http://127.0.0.1:8000. The
   Owner adds the other people on the Users screen, and makes each one a code
   to sign in with.

## Checks and tests

- `uv run pre-commit install` once: the checks then run before every commit.
- `uv run pytest` runs the tests.
- `node --test "tests/js/*.test.js"` runs the JavaScript tests, with Node 24
  and nothing to install ([ADR-0018](docs/adr/0018-javascript-unit-tests-with-node.md)).
- `uv run playwright install chromium webkit` once, then
  `uv run pytest tests/e2e --browser chromium --browser webkit` runs the browser
  tests, in Chrome's and Safari's engines
  ([ADR-0025](docs/adr/0025-browser-tests-with-playwright.md)). One of them
  measures every page for every role: contrast, tap size and width, light and
  dark ([test_every_page.py](tests/e2e/test_every_page.py)). To watch one, add
  `--headed --slowmo 500`.
- `uv run ruff check .` and `uv run ruff format .` check and format by hand.
- `uv run lint-imports` checks by hand that each app imports only from the
  floors below its own; the tests run it too
  ([ADR-0007](docs/adr/0007-apps-in-layers.md)).
- `uv audit --preview-features audit-command` checks every package in
  `uv.lock` for known security issues. It names one in Pillow that has no fix
  yet and that nothing here uses
  ([ADR-0022](docs/adr/0022-item-photos-in-postgresql.md)).
- CI runs all of these on GitHub, plus a secret scan, on every push to `main`
  and every pull request ([ADR-0006](docs/adr/0006-ci-on-github-actions.md)).
- `/health/` answers 200 when the site and its database work, 503 when the
  database does not answer.

## The design system

Every token and component, in every state, light and dark, and the app's
frame, on one lab page. It needs no Django, only a small file server:

1. `uv run python -m http.server 8031 --bind 127.0.0.1` in this folder
2. Open http://127.0.0.1:8031/design/lab/system/
3. Stop the server when done: it serves this whole folder, `.env` too, to
   this computer

## Documentation

- [Plan](docs/PLAN.md): what is built, in what order, and where we are
- [Modules](docs/MODULES.md): what the system does, part by part
- [Screens](docs/SCREENS.md): every screen, who opens it, and how they link
- [Rules](docs/rules/): each part's rules, with IDs
- [Architecture](docs/ARCHITECTURE.md): how the code is organised
- [Design](docs/DESIGN.md): how screens look and behave
- [Glossary](docs/GLOSSARY.md): the one name for each thing
- [Decisions](docs/adr/README.md): why
- [Contributing](CONTRIBUTING.md): how work is done

## License

Proprietary. All rights reserved. The source code is published for viewing
only. See [LICENSE](LICENSE).
