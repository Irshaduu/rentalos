# RentalOS

[![CI](https://github.com/Irshaduu/rentalos/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Irshaduu/rentalos/actions/workflows/ci.yml)

RentalOS runs a business that rents out event equipment: counters, serving
vessels, cloths and showpieces. It knows how many pieces of each item are free on
any day, turns an estimate into a booking, prints the sheet the truck is loaded
with, counts what comes back, and ends with a final bill and its payments.

Its first rule: **nobody can promise pieces that are already promised.**

![Home on a laptop: the month calendar, then one card for each coming event. A past day is red while something on it is still open](docs/pictures/home.png)

<p>
  <img src="docs/pictures/estimate.png" width="32%" alt="The form of an estimate on a phone, with how many pieces are available beside each item, and one that is 2 short">
  <img src="docs/pictures/return-check.png" width="32%" alt="The return check on a phone in dark: each line is counted, one with a broken piece">
  <img src="docs/pictures/overview.png" width="32%" alt="The Overview on a phone in dark: what needs the Owner, the worst first">
</p>

Everything in the pictures is made up. One booking, from the first call to a balance of 0:

![One booking on a phone, step by step: the estimate, the booking, Mark Out, the return check, the final bill and its payment](docs/pictures/one-booking.gif)

## Where it stands

**Release 1 is built:** Home, Availability, Bookings and customers, the Godown,
Accounts, Stock, the Overview, and every paper. Four roles sign in: the Owner,
the Office Staff, the Godown Manager and the Accountant.

**Not done yet:** no server runs, so nobody works with it. It was not tried on a
real phone or a real printer: Safari was tried with its engine on a computer, not on
an iPhone. The texts are ready for Malayalam, and none is translated.
[The plan](docs/PLAN.md) has what is left.

**It works on** an iPhone or iPad with iOS 15.4 or newer (from the iPhone 6s on), and in Chrome 106 or
newer on an Android phone (from Android 6 on) and on a laptop (also Windows 7).
[Where to see the version](docs/RUNBOOK.md#each-device-before-the-first-day), and
[the other browsers](docs/DESIGN.md#devices-and-their-users).

## How it is built

- **Python 3.14, Django 6.1 and PostgreSQL 18.** One application and one database.
- **Pages from the server, with htmx 4** for the parts that change, and small
  JavaScript modules for the rest. No CSS framework and no build step.
- **Apps in layers:** an app imports only from the rows below its own, and a test
  holds it. Inside an app, `services.py` changes data and `selectors.py` reads it.
- **Every rule has an ID, and the tests carry the IDs in their names.** The rules are in plain words in
  [docs/rules](docs/rules/), and each big decision has [its why](docs/adr/README.md).

More: [Architecture](docs/ARCHITECTURE.md).

## What was hard, and how it is solved

**Two people book the last pieces at the same moment.** Each save locks its items, in one order,
before it looks at what is free. The second one waits, then sees what the first one took, and is
refused in clear words.
Code: [`lock_items()`](apps/stock/services.py), [`_refuse_if_short()`](apps/bookings/services.py).
Test: [`test_avail_16_two_estimates_booked_at_one_moment_never_take_the_same_pieces`](apps/bookings/tests/test_at_once.py).

**What is free is a question about time, not about a day.** A load that is back at 11:00 can leave again
at 11:00, and a late one is never free. Nothing about it is stored: it is worked out from the bookings each
time, so it cannot disagree with them. A test lets a made-up office book, change and cancel by chance, beside
a slow count that knows only the rule.
Code: [`look_at_trip()`](apps/stock/availability.py).
Test: [`test_avail_13_no_piece_is_ever_promised_twice_and_none_is_refused_that_is_free`](apps/bookings/tests/test_never_twice.py).

**A balance always adds up.** It is worked out from the bill and its payments. A wrong payment is never
changed: it is marked, and the right one stands beside it. Two payments at one moment never
take the balance below 0.
Code: [`balance_on_each()`](apps/bills/selectors.py), [`correct_payment()`](apps/bills/services.py).
Test: [`test_bill_18_and_20_two_payments_at_one_moment_never_take_the_balance_below_0`](apps/bills/tests/test_at_once.py).

**A bill stays as it was printed.** It keeps its own copy of every line, name and price. A new rent, or a new
address of the business, changes no old bill. The code can only add such a row, never change it.
Code: [`FinalBillLine`](apps/bills/models.py), [`WrittenOnce`](apps/businesses/models.py).
Test: [`test_bill_11_nothing_that_changes_later_changes_a_bill`](apps/bills/tests/test_final_bill.py).

**Each business sees only its own data.** Every query names its business, and a test reads the code of every
query to hold that. PostgreSQL itself refuses a link to a record of another business.
Code: [`SameBusiness`](apps/businesses/constraints.py).
Tests: [`test_bus_5_every_query_in_the_apps_asks_for_its_business_and_its_branch`](tests/test_queries.py),
[`test_bus_6_a_business_sees_only_its_own_records`](tests/test_business_records.py).

**A double tap or a weak signal saves once.** The page makes the key of the new record before it is sent.
So the same form sent twice has the same key, and the second one gets the record that is there.
Code: [`save_once()`](apps/businesses/services.py).
Test: [`test_two_sends_at_the_same_moment_save_one_record`](apps/businesses/tests/test_services.py).

**Every page can be read and tapped.** A browser opens every page as every role, light and dark, at phone, tablet
and laptop width. It measures the contrast, the size of each tap, and that nothing runs off the side.
Code: [accessibility.js](tests/e2e/accessibility.js).
Test: [`test_every_page_at_every_width_light_and_dark`](tests/e2e/test_every_page.py).

**A paper is the same on the screen, in its file and on the printer.** One template makes the page and the PDF. The
server makes the file, so it never depends on somebody's phone, and it reads no address that a person typed.
Code: [`pdf_answer()`](apps/core/pdf.py).
Test: [`test_paper_1_the_page_and_the_file_show_one_paper`](tests/test_papers.py).

**A backup that was never restored is no backup.** CI makes the nightly copy, locks it with a
key, brings it back into an empty database and compares every row.
Code: [backup.sh](deploy/backup/backup.sh), [restore.sh](deploy/backup/restore.sh).
Test: [try_backup.py](tests/image/try_backup.py).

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
   a made-up business: its stock, its customers, one person for each role,
   estimates and bookings around today (some over, some out, one late, one short),
   and its final bills and payments of the last six months. It takes about half a minute,
   and prints a sign-in code for each person.
7. Open http://127.0.0.1:8000 and type one of the codes. To see two roles side
   by side, open a private window for the second.

A code works once, for 10 minutes ([ADR-0019](docs/adr/0019-sign-in-with-codes.md)).
Run `demo` again for new ones: it changes nothing else. On a server it runs only
where `SENTRY_ENVIRONMENT` says staging, and with `--staging`, so it never fills a
real business's server.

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

No server runs yet. [The runbook](docs/RUNBOOK.md) has every step a person does: the first
set-up, a release, the way back, a copy brought back, a day the system is down.

## The design system

Every token and component, in every state, light and dark, and the app's
frame, on one lab page. It needs no Django, only a small file server:

1. `uv run python -m http.server 8031 --bind 127.0.0.1` in this folder
2. Open http://127.0.0.1:8031/design/lab/system/
3. Stop the server when done: it serves this whole folder, `.env` too, to
   this computer

## Documentation

- The guides, one page for each role: [Owner](docs/guides/owner.md),
  [Office Staff](docs/guides/office-staff.md),
  [Godown Manager](docs/guides/godown-manager.md),
  [Accountant](docs/guides/accountant.md)
- [Plan](docs/PLAN.md): what is built, in what order, and where we are
- [Modules](docs/MODULES.md): what the system does, part by part
- [Screens](docs/SCREENS.md): every screen, who opens it, and how they link
- [Rules](docs/rules/): each part's rules, with IDs
- [Architecture](docs/ARCHITECTURE.md): how the code is organised
- [Runbook](docs/RUNBOOK.md): what the developer does on a server
- [Design](docs/DESIGN.md): how screens look and behave
- [Glossary](docs/GLOSSARY.md): the one name for each thing
- [Decisions](docs/adr/README.md): why
- [Contributing](CONTRIBUTING.md): how work is done
- [Change log](CHANGELOG.md): what each release brings

## License

Proprietary. All rights reserved. The source code is published for viewing
only. See [LICENSE](LICENSE).
