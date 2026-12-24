# RentalOS

Runs an event equipment rental business: stock, what is available on every
date, estimates and bookings, the godown's loading and return, final bills
and payments.

> **Status: Release 1 is being built in four stages: stages 1 and 2 are
> built, and stage 3 has begun.**
> Tools, code checks, CI, the safe Django base, the business base, the page
> base (the design system, its lab and the state pages), signing in, the four
> roles, the Users screen, the business details for the papers,
> [Home](docs/design/home.md), [Stock](docs/design/stock.md), [Availability](docs/design/availability.md), the
> [bookings](docs/design/bookings.md) with their
> [payments](docs/design/payments.md), their
> [final bill](docs/design/final-bill.md) and the
> [estimate as a paper](docs/design/estimate-paper.md), the
> [customers](docs/design/customers.md) and the
> [Godown's timetable, Mark Out and the return check](docs/design/godown.md),
> with its [Loading Sheet](docs/design/loading-sheet.md) and the
> [Missing & Damage bill](docs/design/damage-bill.md), are in place, with a
> made-up business to try them with.
> Every part's rules, every screen's design and every decision are written.
> What comes next is in [the plan](docs/PLAN.md).

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and PostgreSQL 18
([ADR-0002](docs/adr/0002-python-3-14-and-uv.md),
[ADR-0004](docs/adr/0004-postgresql-18-on-every-machine.md)). The papers, which
the server makes as PDF files, also need Pango
([ADR-0023](docs/adr/0023-papers-made-by-the-server.md)). Without it everything
else works, and the tests of the papers fail:

- Debian or Ubuntu:
  `sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`
- Windows: [MSYS2](https://www.msys2.org/), then in its own terminal
  `pacman -S mingw-w64-ucrt-x86_64-pango`, and in `.env` the last line of
  `.env.example`

1. `uv sync` installs Python 3.14 and every dependency.
2. Copy `.env.example` to `.env` and fill in the values.
3. Create the PostgreSQL user and database named in `.env`. The user may create
   databases, for the tests. With the names of `.env.example`:

   ```
   createuser -U postgres --createdb --pwprompt rentalos
   createdb -U postgres --owner rentalos rentalos
   ```

   The first one asks for a new password twice: type the `DB_PASSWORD` of your
   `.env`. Each one then asks for the password of `postgres`, chosen when
   PostgreSQL was installed. On Windows both are in
   `C:\Program Files\PostgreSQL\18\bin`.
4. `uv run python manage.py migrate`
5. `uv run python manage.py runserver`, and leave it running.
6. In a second terminal, `uv run python manage.py demo` fills the database with
   a made-up business: its stock, its customers, one person for each role, and
   estimates and bookings around today: some over, some out, one late, one short.
   It prints a sign-in code for each person.
7. Open http://127.0.0.1:8000 and type one of the codes. To see two roles side
   by side, open a private window for the second.

A code works once, for 10 minutes ([ADR-0019](docs/adr/0019-sign-in-with-codes.md)).
Run `demo` again for new ones: it changes nothing else. It refuses to run where
DEBUG is off, so it never fills a real business's server; on staging, add
`--staging`.

The made-up bookings stand around the day `demo` was first run, so after a few
days many loads are late. To begin again on your own machine,
`uv run python manage.py flush` empties the whole database, then run `demo`.

To begin with an empty business instead:
`uv run python manage.py set_up_business "My Rentals" "Anjali" anjali@example.com`.
Its Owner signs in with that email and a code sent to it; on your own machine
the email is printed in the terminal where `runserver` runs. They then add the
other people on the Users screen.

### Load a stock list

A business that has its items in a spreadsheet does not type them again
(STOCK-22 in [the rules of Stock](docs/rules/stock.md)):

1. Name the columns in the first row, in any order: Name, Category, Pieces,
   Rent, Purchase price. [stock-list.csv](docs/guides/stock-list.csv) is a
   made-up list to begin from: take its rows out. Take every other column out
   too, like a note.
2. One row for each item. An amount has no comma and no rupee sign, like
   2950.50, and pieces are a whole number. The file holds what a cell shows, so
   give these columns the plain number format (General in Excel, Automatic in
   Google Sheets). Only the purchase price may stay empty.
3. Save it as a CSV in UTF-8, or Malayalam letters are lost. In Excel: Save As,
   then "CSV UTF-8 (Comma delimited)". In Google Sheets: File, Download,
   "Comma-separated values".
4. `uv run python manage.py load_stock stock-list.csv anjali@example.com`, with
   the email the Owner signs in with.

It saves every row or none. When something is wrong, it names each wrong row by
its number in the spreadsheet and says what to do. An item is never deleted, so
load the list on your own machine first, and look at it in Stock. The photos are
added there later, item by item.

## Checks and tests

- `uv run pre-commit install` once: the checks then run before every commit.
- `uv run pytest` runs the tests. With `-n auto` they run side by side on every
  core, as in CI ([ADR-0029](docs/adr/0029-ci-runs-the-tests-side-by-side.md)).
- `node --test "tests/js/*.test.js"` runs the JavaScript tests, with Node 24
  and nothing to install ([ADR-0018](docs/adr/0018-javascript-unit-tests-with-node.md)).
- `uv run playwright install chromium webkit` once, then
  `uv run pytest tests/e2e --browser chromium --browser webkit` runs the browser
  tests, in Chrome's and Safari's engines
  ([ADR-0025](docs/adr/0025-browser-tests-with-playwright.md)). One of them
  measures every page for every role: contrast, tap size and width, light and
  dark ([test_every_page.py](tests/e2e/test_every_page.py)); with the
  environment variable `ONLY_PAGES=customer`, only the pages with that word in
  their name. To watch one, add `--headed --slowmo 500`.
- `uv run ruff check .` and `uv run ruff format .` check and format by hand.
- `uv run lint-imports` checks by hand that each app imports only from the
  floors below its own; the tests run it too
  ([ADR-0007](docs/adr/0007-apps-in-layers.md)).
- `uv audit --preview-features audit-command` checks every package in
  `uv.lock` for known security issues. It names one in Pillow that has no fix
  yet and that nothing here uses
  ([ADR-0022](docs/adr/0022-item-photos-in-postgresql.md)).
- CI runs all of these on GitHub, plus a secret scan, on every push to `main`
  and every pull request ([ADR-0006](docs/adr/0006-ci-on-github-actions.md)). For
  a pushed branch with no pull request yet: `gh workflow run CI --ref <branch>`.
- CI also builds the image that a server runs, starts it as the host will, signs
  a person in and makes a paper
  ([try_image.py](tests/image/try_image.py)). Then it makes a copy of the database,
  restores it and compares every row
  ([try_backup.py](tests/image/try_backup.py)). Both need Docker, so they do not
  run on a laptop without it.
- `/health/` answers 200 when the site and its database work, 503 when the
  database does not answer.

## A server

Everything a server needs is in this repo, so no setting lives only at the host
([ADR-0026](docs/adr/0026-hosting-on-render-from-a-dockerfile.md)):

- [Dockerfile](Dockerfile): the image, with the same Python and packages as here,
  and what draws the papers
- [render.yaml](render.yaml): staging and production, their databases, the
  nightly clean-up and copy, and the name of every setting
- [deploy/backup/](deploy/backup/): the nightly copy of the database, and how it
  comes back
- [production.py](config/settings/production.py): the settings of a server. It
  needs its values from the environment, never from a file in the repo
- [release.yml](.github/workflows/release.yml): sends a release tag to production,
  once a person has set the host's address as a secret

No server runs yet. When staging does, two things are proved there first:

- **An error arrives, with no customer data** ([ADR-0027](docs/adr/0027-error-tracking-without-customer-data.md)):
  put the project's address in `SENTRY_DSN`, then in the server's shell
  `uv run python manage.py shell --command "raise ValueError('made up')"`. The
  report at Sentry says "ValueError" and "staging", and nowhere "made up".
- **Nobody can write their own internet address** (SIGN-21 in
  [the rules of sign-in](docs/rules/sign-in.md)): set `CLIENT_IP_HEADER` to
  `CF-Connecting-IP`, the header that the proxy in front of Render writes, then
  run [try_address_limit.py](tests/image/try_address_limit.py) with the address
  of the site, on the name that people will use. When it says Good, type
  `ZZZZ-ZZZZ` on the sign-in page at once, from a phone on mobile data. It must say
  that the code does not work. When it says that you have to wait, the header holds
  one address for everybody, and one stranger could keep all of them out. Only
  when both are right, set it at the real server too. Otherwise leave it empty
  there: sign-in then works with its other limits.

### The nightly copy

The host keeps the database of the last days by itself. Each night one more copy
goes to a bucket outside the host, in case its account is ever lost. Before the
real server is used:

1. `age-keygen -o ~/rentalos-key.txt` on your own machine
   ([age](https://github.com/FiloSottile/age)), outside this folder. It prints the public key: that one
   goes into `BACKUP_RECIPIENT`. The file opens every copy, and without it nobody
   can. Keep it in two places, never at the host and never in this repo.
2. A private bucket, at another company than the host. Lock it, so that nobody can
   change or delete a copy for 30 days, and let it delete each one after 90. Its
   name, its address and a token for this bucket alone go into the other
   settings. `render.yaml` names Cloudflare R2; for another one, change
   `RCLONE_S3_PROVIDER` there.
3. Run the job once by hand at the host, and see the copy in the bucket.

Then, and each month, bring the newest copy back on your own machine. Its date also
says that the job still runs. Save it outside this folder too. It needs age and
PostgreSQL's own tools. On Windows, use Git Bash, not PowerShell, and type
`export PATH="/c/Program Files/PostgreSQL/18/bin:$PATH"` first:

```
createdb -U postgres --owner rentalos rentalos_restored
export PGHOST=localhost PGUSER=rentalos PGPASSWORD=... PGDATABASE=rentalos_restored
bash deploy/backup/restore.sh ~/rentalos-2027-01-15T203000Z.dump.age ~/rentalos-key.txt
```

With `DB_NAME=rentalos_restored`, the app then shows it. It is the real business:
delete the copy and the database when you are done.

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
