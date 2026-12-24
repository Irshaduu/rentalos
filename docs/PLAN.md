# Plan

What we build, in what order, and where we are.
How we work: `CONTRIBUTING.md`. Structure: `docs/ARCHITECTURE.md`.
Parts: `docs/MODULES.md`. Design: `docs/DESIGN.md`. Why: `docs/adr/`.

**Now:** the first three of the four stages below are built: the base and stock,
Bookings, and Godown and money. Stage 4 has begun. The whole map is drawn, and every part's rules and every screen's
design are written. Each role signs in and stands in the app's frame, the
Owner has the Users screen and the business details for the papers, the
stock list can be filled, with photos, and one command fills an empty
database with a made-up business to try it with, from its first calls to its last payments. Of stage 2, every rule under
the bookings is built, with their list, the page of one booking, the form
that makes and changes them, the paper that goes to the customer, the
customers' pages, Availability, and Home, where everyone lands. Of stage 3, the
godown has its timetable, prints its Loading Sheet, marks a load Out and counts
what came back, the office sends the Missing & Damage bill, a booking's payments
are taken and corrected on its page, its final bill is made, printed and
cancelled, and Accounts lists the money work that waits. Of stage 4, the first
stock list can be loaded from a file, everything a server needs is in the repo,
and the Owner has the Overview.
**Alongside:** the written agreement with the client, needed before go-live,
not before code.

Marks: `[x]` done, `[~]` in progress, `[ ]` to do

---

## Goal

- A rental system for one business: stock, what is available on every date,
  estimates and bookings, the godown's loading and return, final bills and
  payments (`docs/MODULES.md`, Release 1).
- Live for the client's busy season, December and January, one part at a
  time, the most painful first.
- Ready for more godowns, branches and businesses later, without rebuilding.
- Built in small, reviewed, tested steps.

## Decided

- **One codebase, ready for many businesses and branches** (ADR-0012). A
  second godown, branch or business is set up, never rebuilt. SaaS business
  features wait until a second business wants the system.
- **Release 1 now, Release 2 (staff and salary) after Release 1 is stable.**
  Release 1 is already ready for Release 2 (`docs/MODULES.md`).
- **Parts go live one by one after stage 4,** the most painful first. No
  stage waits for a server; each ends with a running app. The client's
  notebook runs alongside for the first weeks.
- **The whole map first, in low detail:** every screen
  (`docs/SCREENS.md`), the booking's journey (`docs/MODULES.md`), who may
  do what (`docs/rules/roles.md`) and the data map
  (`docs/ARCHITECTURE.md`). So the base is built for all of it, and each
  part adds its own detail in its loop.
- **Every screen is designed before its code** (`docs/DESIGN.md`): Home and
  Stock with the developer over many rounds, the others from what those two
  share. The people who will use a part try it on staging before it goes
  live, which is also their training.
- **Dates come from measured time.** Each step's hours are recorded
  (privately, per branch) and size the next steps. No date is given from a
  guess.
- **Release 1 is built in four stages, one after the other** (decided
  2026-12-23). The hosting comes last, because its accounts need the client;
  everything about deploying is in the repo by then.
- **The most-used items are entered first.** The rest of the stock follows.
- **Quality never waits for the deadline.** Scope can wait; correctness,
  edge cases and tests never do.
- **No accounting is rebuilt.** Tally stays with the accountant; GST bills
  come later, when the business needs them.
- **The written agreement is needed before go-live.** Code does not wait for
  it.

## Lessons we start with

From the developer's earlier projects:

| What went wrong before | Rule now |
|---|---|
| Building began with no plan, part list or screen design | Plan, part list and the main screens designed before code |
| Everything was built before anything went live | Each stage ends with a running app, checked by use, and parts go live one by one |
| Work began before a written agreement | The agreement before go-live |
| Changes merged with no review step | Every change reviewed before merge |
| Tests run by hand, sometimes only part of them | CI runs every check on every pull request |
| No JavaScript ever ran under test | Browser tests for the key flows |
| One rule copied into many screens | One implementation per rule |
| CSS and JS written inside templates | Static files, a design system, a strict CSP |
| Code assumed one business | Ready for more godowns, branches and businesses from the first model |
| Stock moved through signals, an invisible flow | Explicit service calls; no business logic in signals |
| A service worker re-sent form POSTs, which some browsers dropped | A save is never sent again by itself |
| One thing had two names | One name per thing (`docs/GLOSSARY.md`) |
| Back, after signing out on a shared laptop, showed a bill again | A signed-in page is never kept by the browser |
| Client names and a phone number inside the repo | No real people or data in the repo |
| Deploy settings lived only in the hosting dashboard | Everything about deploying lives in the repo |

---

## The four stages

Each stage is one run of work with its own pull requests, and ends with
`main` green, the app running with made-up data, and this plan up to date.
The steps below hold each stage's tasks.

| Stage | Builds | Steps | At its end |
|---|---|---|---|
| 1. Base and stock | Sign-in, users and roles, the app's frame, money and formats, saving once, browser tests, business details, and all of Stock | 1, 3 | Each role signs in, and the stock list can be filled |
| 2. Bookings | Availability, customers, venues, estimates with their paper, follow-ups, bookings, borrowed items, and Home | 4, 7 | The office can promise pieces, and nobody can promise them twice |
| 3. Godown and money | The Loading Sheet, Out, the return check, missing and broken pieces; extra charges, the final bill, payments, Accounts, every other paper | 5, 6, 7 | One booking runs from the first call to a balance of 0 |
| 4. Ready to ship | The Overview, loading the first stock list, everything about deploying, backups, errors, a security pass, speed, the key flows in a browser, and the guides | 2, 8 | A server can be set up from the repo alone |

What stays for people after stage 4: the host's, the mail's and the backup's
accounts, the address, the client's answers and details, and the try on the
client's own phones and printer. Each step is in `docs/RUNBOOK.md`.

---

## Steps

Each step goes through the loop in `CONTRIBUTING.md`, in one or more pull
requests. Base work gets its own pull request, just before the page that
first uses it.

| # | Step | Stage | Status |
|---|---|---|---|
| 0 | Setup | | `[x]` |
| 1 | Core base | 1 | `[x]` |
| 2 | Going live | 4 | `[~]` |
| 3 | Stock | 1 | `[x]` |
| 4 | Availability and bookings | 2 | `[x]` |
| 5 | Godown out and return | 3 | `[x]` |
| 6 | Accounts and bills | 3 | `[x]` |
| 7 | Borrowed items | 2, 3 | `[x]` |
| 8 | Close Release 1 | 4 | `[~]` |
| 9 | Release 2: staff and salary | | `[ ]` |
| Later | SaaS business features | | `[ ]` |

### Alongside: the client

- [ ] The written agreement, before go-live (kept privately, outside this
      repo)
- [ ] The points to settle in `docs/MODULES.md`, each confirmed or left at
      its default
- [ ] The list of the most-used items, with their photos, from the client
- [ ] The logo and the details printed on the Loading Sheet and the bills
- [x] The devices: an iPhone, an Android phone, a tablet, the office's
      Windows laptop and the Accountant's own laptop (`docs/DESIGN.md`).
      The printer is point 22 in
      `docs/MODULES.md`

### Alongside: running it, from the first part live

- [ ] Releases at a quiet time agreed with the client, never during loading
      or an event
- [x] An incident plan: what to do when the system is down, and who to
      tell; the client's notebook is the fallback (`docs/RUNBOOK.md`)
- [ ] Short training for each role, when its first part goes live
- [ ] Monthly: a test restore, a cost check, and dependency updates
      (`docs/RUNBOOK.md`, Each month)
- [ ] Client feedback becomes issues

### Step 0: Setup

- [x] Python 3.14 with uv (ADR-0002), Django 6.1 (ADR-0003), PostgreSQL 18
      (ADR-0004)
- [x] Code checks and tests: ruff, pre-commit, pytest-django (ADR-0005)
- [x] CI: code checks, tests, missing migrations, dependency audit, secret
      scan (ADR-0006); the health check
- [x] Apps in layers, checked by the tests (ADR-0007); UUID7 keys (ADR-0008)
- [x] Safe defaults: every page needs sign-in, a strict CSP, a signed-in page
      is never kept by the browser, a small admin
- [x] The user model, before any other app's first migration
- [x] Translatable text from the first app (ADR-0009)
- [x] The pull request template with the definition of done
- [x] The repository on GitHub, public; `main` pushed and protected: the
      four checks, rebase only, auto-merge, push protection (ADR-0006)

### Step 1: Core base

What every later part stands on. Each piece is re-checked for this client
before it is built, and brings its rules into `CONTRIBUTING.md` and its
tests in the same pull request.

- [x] The whole map, in low detail: every screen, the booking's journey,
      who may do what, the data map, the client's questions in one list,
      and availability by time (ADR-0013)
- [x] The business, its branches and godowns (ADR-0014,
      `docs/rules/businesses.md`): every record belongs to one business,
      most also to a branch; a link never crosses to another business's
      record; a test shows each business only its own records
- [x] The page base: the base page, the state pages (`docs/DESIGN.md`),
      and the design system with its lab in `design/lab/system/`: tokens,
      components, the look of the app's frame, icons (ADR-0016) and the
      font (ADR-0017)
- [x] The packages brought up to date first: Django 6.1.4 is a security
      release
- [x] Users and roles (ADR-0019 for sign-in, ADR-0020 for roles), from
      `docs/rules/sign-in.md` and `docs/rules/roles.md`: the
      four roles, the sign-in page, the app's frame with each role's menu,
      a mark on every page naming what it needs, a test of every page for
      every role, with the answers typed by hand, and the Owner's Users
      screen; how a business is set up with its first Owner, how each page
      finds its business and branch, and the check that a form's link
      field starts empty
- [x] htmx 4.0.2, with its checksum (ADR-0011): a box opens over its page,
      and the busy button frees a form whose answer stays on the page. With
      no internet a save says "Not saved", and nothing typed is lost
- [x] Money: one column and one box for every amount (ADR-0028), and one
      box for a count of pieces
- [x] Indian dates and numbers on screen, from one formats file
- [x] A double tap or a weak signal never saves a record twice: the server
      is the guard (`save_once`); the button only shows it is busy
- [x] A save changes only what the person changed, so two people working on
      one record never undo each other's work (`ChangeForm`)
- [x] A longer list never means more queries: a test for every page that
      shows rows
- [x] JavaScript unit tests with Node's own test runner, with the first JS
      module, the busy button (ADR-0018, and a step in CI)
- [x] Browser tests, with the app's frame: every page measured for every
      role, and signing in (ADR-0025)
- [x] Business details, for the top of every paper
      (`docs/rules/papers.md`)
- [x] One command that fills an empty database with a made-up business, for
      the developer's laptop, staging and the pictures in the README. Each
      later part adds its own records to it

### Step 2: Going live

- [ ] The host agreed with the client: ADR-0026 recommends Render; whose
      account, and the address
- [x] Production settings, and everything about deploying, in the repo;
      migrations run before traffic moves (ADR-0026). CI builds the server's
      image and tries it
- [ ] Staging (fake data) and production; `main` goes to staging, a release
      tag goes to production
- [x] The nightly copy outside the host, in the repo; CI makes one and restores
      it (ADR-0026)
- [ ] The bucket and its keys, and one restore of a real copy
      (`docs/RUNBOOK.md`)
- [x] Error tracking with no customer data in a report or a log (ADR-0027)
- [ ] The accounts for errors and for the uptime monitor, which asks `/health/`;
      one made-up error seen from staging
- [ ] The production mailer, for the Owner's sign-in codes (ADR-0019),
      with the domain's SPF, DKIM and DMARC records
- [x] Static files with hashed names, served by the app (ADR-0026). The papers
      find their stylesheets under those names too
- [x] Safe-migration rules written down, before the first real data
      (`CONTRIBUTING.md`, Migrations)
- [x] `manage.py check --deploy` clean in the tests, and the admin off on the
      server (ADR-0026)
- [ ] A security review against the OWASP Top 10
- [x] A clean-up of ended sessions, each night (ADR-0019)
- [x] A limit on sign-in tries for each internet address, read safely behind
      the host's proxy (SIGN-21). A setting turns it on, once it is proved on
      staging (`docs/RUNBOOK.md`)
- [x] `docs/RUNBOOK.md`: the first set-up, deploy, roll back, restore a backup, a
      day the system is down, a new secret key (ADR-0019)
- [ ] Its first set-up walked on staging, with one rollback and one restore, and put
      right where the host differs
- [ ] The go-live position, before the client relies on availability: the
      stock owned, and every booking already promised for a future date, on a
      day when nothing is out (BOOK-23)
- [ ] `CHANGELOG.md`, with release notes in plain words, from the first
      release tag

### Step 3: Stock

- [x] Everything under the pages of Stock (`docs/rules/stock.md`): items,
      categories, every change to a count or a price kept, the list and its
      search, and what is available, worked out from what holds pieces
      (ADR-0021). Nothing holds pieces until the bookings
- [x] The pages: the list, the item box, adding and changing an item, and
      changing the count
- [x] A photo for each item (ADR-0022)

### Step 4: Availability and bookings

- [x] Everything under the pages of bookings (`docs/rules/bookings.md`,
      `docs/rules/availability.md`): the records, making and changing an
      estimate, booking it, cancelling, the follow-ups, borrowed items and
      hand-overs. What is available is read from the bookings, and two saves
      never take the same pieces (ADR-0013, ADR-0021). What waits for the godown
      comes in step 5
- [x] The page Availability, with the calendar that Home shows too
      (`docs/rules/availability.md`)
- [x] Customers with their list, page and box, and venues with their map link
      (`docs/rules/bookings.md`)
- [x] The list of bookings with its calls, the page of an estimate or a booking,
      its boxes (call again, cancel, the map link), and the box that puts two
      customers together
- [x] The tool that makes every paper: one template for the screen and its PDF
      (`docs/rules/papers.md`, ADR-0023). The estimate is the first paper
- [x] The form of an estimate, with Edit, Copy and Book now
      (`docs/rules/bookings.md`)
- [x] The estimate's paper, with its page to share, download or print it, and the
      day it was first sent (ADR-0023)
- [x] Home, with its calendar, the event cards, the details box and the box of a
      day (`docs/rules/bookings.md`, Home). Its marks on past days come in steps 5
      and 6
- [x] Bookings in the made-up business, around the day the command is run, and
      two journeys in a browser: from an estimate on a phone to Home, and two
      people who book the last pieces
- [x] Stock finished with real bookings: STOCK-9, STOCK-10, and who has the
      pieces on the item box

### Step 5: Godown out and return

- [x] The Godown timetable, Mark Out with its undo and a second trip, and a new
      time back for a load that is Out (`docs/rules/godown.md`)
- [x] Edit on a booking that is Out, Back or Billed, with only what BOOK-15 allows:
      also the way to add a second trip
- [x] The Loading Sheet, with a word when it changed after its last print, and the
      delivery list
- [x] The return check, counted again too, with what is typed kept on the phone;
      the missing and broken pieces, what of them comes back later, and what one
      borrowed piece costs (`docs/rules/godown.md`)
- [x] The Missing & Damage bill, sent once every piece on it has its price
- [x] Home finished: a load not back yet, and the godown's next steps (HOME-4,
      HOME-5)

### Step 6: Accounts and bills

- [x] Payments: added in one way or in two, corrected, and what is still to pay
      on the booking's page; who cancels is told what was paid (BOOK-21)
- [x] Extra charges, the discount, the round-off, the final bill with its paper
      and its cancel, a charged piece that is found, and the balance with no
      payment above it (`docs/rules/bills.md`, ADR-0024)
- [x] Accounts, all payments, and money to give back, keep or move
- [x] The money on earlier pages: a bill to make and a balance on Home's
      calendar (HOME-4), and what a customer owes (CUST-6)
- [x] Loads, counts, final bills and payments in the made-up business, with the
      five months before; a journey in a browser from the load to a balance of 0;
      and a test of random stories, after which the stock, the holds and the
      balances equal their rows

### Step 7: Borrowed items

- [x] Borrowed items on a booking and on its page, with their rent, their cost to
      us and what is left (`docs/rules/bookings.md`)
- [x] Borrowed items on the form, also made from a short line with one tap
- [x] Borrowed items on the estimate's paper
- [x] Borrowed items on the return check, and given back to their owner
- [x] Borrowed items on the Loading Sheet and the delivery list
- [x] Borrowed items on both bills

### Step 8: Close Release 1

- [x] One browser test of the whole journey: sign in, make a booking, load
      it, return it, make its bill, take its payment
- [x] The full test suite timed, with a time limit in CI
- [x] Every main page measured with 500 items and 2,000 bookings, and what was slow
      made quick (BOOK-26)
- [x] The Overview (`docs/rules/overview.md`)
- [x] Money to give back, keep or move on the Overview (OVER-2)
- [x] Loading the first stock list from a file (STOCK-22)
- [x] A page size limit, measured with a browser set to act like a slow
      phone, checked in CI
- [ ] A short guide for each role, in plain words
- [ ] Each part signed off by the client

### Step 9: Release 2: staff and salary

- [ ] Every row of Release 2 in `docs/MODULES.md`, through the loop

### Later: SaaS business features (ADR-0012)

- [ ] Only when a second business wants the system: sign-up, subscription
      billing, a platform admin panel, module switches
- [ ] Before a second business shares a server: an Owner who adds an Owner is
      told when another business has that email (SIGN-3). Decide then what the
      page says
- [ ] PostgreSQL row-level security as a second guard, before a second
      business's data shares a database
