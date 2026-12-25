# Architecture

How the code is organised. What is planned: `docs/PLAN.md`. Why: `docs/adr/`.

The layers and the inside of every app are decided (ADR-0007). Of the list of
apps, only `staff` is still a plan: its place is checked again when it is built.

---

## What we optimise for

- **Availability is always right.** Nobody can promise pieces that are
  out, booked or missing. This is the client's first rule.
- **Correct money.** Every rupee traceable to the record that moved it.
- **Safe for many businesses.** No data can cross from one business to
  another (ADR-0012).
- **Nothing lost.** A record is never deleted; a cancelled or changed one is
  kept and marked.
- **Easy to change.** Every rule has one home, so anyone can say which file
  to change when a rule changes.
- **Simple to run.** One application and one database per deployment.

## Deployment model

One repository and one codebase, on every server (ADR-0012):
- **dedicated:** one business on its own server;
- **shared:** many businesses on one server, each seeing only its own data.

What differs between servers is configuration (environment variables), and
between businesses their own settings, never code.

## Project layout

```
rentalos/
├── apps/              all Django apps (below)
├── config/            settings (base, local, test, production), urls, wsgi, health
│                      check, how a server writes its log, what the site
│                      does not take
├── templates/         the base page, the app's frame, a box as a page, a paper as
│                      a page and as a file, the state pages; components/ for
│                      what several pages share
├── static/            the design system's CSS, the icons, the font, shared JS;
│                      vendor/htmx/ (ADR-0011)
├── design/lab/system/ the design system's lab page, never imported by the app
├── tests/             project-wide tests (settings, safe defaults, layers, keys,
│                      the page base, every page for every role, query counts);
│                      tests/js/ for the JavaScript modules;
│                      tests/e2e/ for the browser tests (ADR-0025);
│                      tests/image/ for the server's image (ADR-0026)
├── deploy/backup/     the image of the nightly copy, and the two scripts that make
│                      one and bring one back (ADR-0026)
├── docs/              the plan, the rules, the decisions, the runbook; guides/ for the
│                      people who use the system
├── .github/           CI, the release, and the pull request template
├── Dockerfile, .dockerignore, gunicorn.conf.py, render.yaml
│                      the image a server runs, how it serves, and the servers as
│                      code (ADR-0026)
├── pyproject.toml     dependencies, ruff, import-linter and pytest settings
├── uv.lock            exact versions of every dependency
└── manage.py, README.md, CLAUDE.md, CONTRIBUTING.md, CHANGELOG.md, LICENSE,
    .env.example, .pre-commit-config.yaml
```

`locale/` comes when Malayalam is wanted, with its line in `.dockerignore`.

## Apps: small, each answering one question

| App | Holds | Built in |
|---|---|---|
| `core` | shared tools: the base model that gives every model its UUID7 key (ADR-0008), the icon tag (ADR-0016), money, Indian formats, phone numbers, reading a photo, the answers to htmx, what every form shares, a day named in an address, the words of a search, the paper tool (ADR-0023), and the list of sources (ADR-0021). No business rules | step 0, then each stage |
| `users` | users, their memberships (each with its role), sign-in, and the business's details for the papers, because each save keeps who made it | step 0 (the user), step 1 |
| `businesses` | the business, its branches and godowns; the base of every business record; saving once | step 1 |
| `stock` | items, categories, item photos, how many pieces each item has, and how many are available: it owns the question, and asks the apps above for what holds pieces (ADR-0021) | step 3, step 4 |
| `customers` | event companies and direct parties: the record, its form and its services. Their pages show bookings, so those live in `bookings` | step 4 |
| `bookings` | estimates, follow-ups, bookings with their event details, venues, borrowed items, and the customers' pages | step 4 |
| `godown` | the Loading Sheet, Out, the return check, the Missing & Damage list and its bill, Recovered | step 5 |
| `bills` | extra charges, the final bill, the discount, the round-off, payments, the balance, money to give back, and the pages Accounts and All payments | step 6 |
| `home` | the pages that look across every part: Home, the details box, a day of the calendar, Availability (it shows the calendar), and the Owner's Overview. It has no records and no services of its own: what saves over Home, like Mark Out, is the box of the app below it | step 4, step 8 |
| `staff` | staff, their work on bookings, attendance, wages (Release 2) | step 9 |

An app is created with its first real code: a model, a page or a shared
tool. No empty apps.

## Layers: who may import whom

```
Top        home                      (nothing imports it)
Business   bills
           godown, staff
           bookings
           stock, customers
Base       users
           businesses
           core
```

- An app may import only from apps in **lower rows**, never the same row,
  never above.
- **Model links follow the same rule.** A model links only to its own app's
  models or to lower rows. A link written as text
  (`ForeignKey("bookings.Booking")`) needs no import, so import-linter cannot
  see it; a test does.
- **A page lives in the lowest app that may read everything on it.** So a
  customer's page is in `bookings`, and Availability is in `home`.
- A lower app never reads an upper one. When its service needs data that an
  upper app creates, the upper app's service passes it down: Mark Out and its
  undo (`godown`) hand the loaded pieces to a service in `bookings`, which
  keeps them on the line in the same save, and a test holds that they equal
  the sum of the Outs that count. The final bill (`bills`) hands down in the same
  way: `godown` marks what it charges and `stock` counts it out, in its one save.
- When a lower app's page or count needs it, the lower app keeps a short list
  of sources, and each upper app adds one function to it from its `ready()`
  (ADR-0021): what holds pieces (`stock`), the cards of a booking's page
  (`card_sources`, `apps/bookings/cards.py`), what was paid on a booking
  (`paid_sources`, `apps/bookings/paid.py`) and its balance once it is billed
  (`balance_sources`, `apps/bookings/balance.py`). A source only reads. One that
  hands down something to show checks the permission itself; `paid_so_far()` and
  `balances_of()` give plain amounts, so whoever asks checks first.
- `staff` sits above `bookings`, because staff are given work on a booking.
  Release 2 then adds its app without changing Release 1.
- The row order lives in the `import-linter` settings in `pyproject.toml`,
  so it has one home. `tests/test_layers.py` runs import-linter and checks
  every model link against the same rows. A new app is placed there in the
  same commit.

## Data map

Every record of Release 1, its links, and where Release 2 joins. Each
part's plan settles its own fields, and changes this map in the same pull
request.

- **Every record belongs to one business** (ADR-0012), except the user and
  the user's sign-in codes. A record marked "Yes" under Branch also belongs
  to a branch.
  These two links are left out of the picture, so it stays readable.
- **A link points down the layers:** every arrow goes from a record to a
  record it links to, in its own app or a lower one. The dotted arrows are
  Release 2.
- **Availability has no record, on purpose.** What holds pieces (a booking, a
  load not back, missing pieces) is read from these records (ADR-0021).
- **An estimate and its booking are one record,** so one number runs from the
  estimate to the final bill (BOOK-1).
- **Money kept from a cancelled booking is a row beside its payments,** shown
  as a cancellation charge, so that booking's money adds up to 0 like any other
  (BILL-23).
- **Left out of the picture, so it stays readable:** the lines of an Out, of a
  return check and of a final bill, the two number counters, and the user on
  every row that keeps who.

```mermaid
flowchart LR
    subgraph app_bills ["bills"]
        extracharge["Extra charge"]
        finalbill["Final bill"]
        payment["Payment"]
    end
    subgraph app_godown ["godown"]
        sheetprint["Sheet print"]
        outload["Out"]
        returncheck["Return check"]
        missing["Gone pieces"]
        gonestep["Step of gone pieces"]
        borrowedprice["Price of a borrowed piece"]
        givenback["Given back"]
    end
    subgraph app_staff ["staff, Release 2"]
        staff["Staff"]
        work["Work on a booking"]
        wages["Attendance and wages"]
    end
    subgraph app_bookings ["bookings"]
        booking["Booking"]
        line["Booking line"]
        borrowed["Borrowed item"]
        followup["Follow-up"]
        statuschange["Status change"]
        bookingchange["Booking change"]
        venue["Venue"]
    end
    subgraph app_customers ["customers"]
        customer["Customer"]
    end
    subgraph app_stock ["stock"]
        item["Item"]
        category["Category"]
        countchange["Count change"]
        pricechange["Price change"]
        namechange["Name change"]
        photo["Item photo"]
    end
    subgraph app_users ["users"]
        user["User"]
        membership["Membership"]
        signincode["Sign-in code"]
        details["Business details"]
    end
    subgraph app_businesses ["businesses"]
        business["Business"]
        branch["Branch"]
        godownplace["Godown"]
    end

    extracharge --> booking
    finalbill --> booking
    payment --> booking
    sheetprint --> booking
    outload --> booking
    returncheck --> booking
    missing --> returncheck
    missing --> line
    missing --> borrowed
    gonestep --> missing
    borrowedprice --> borrowed
    line --> booking
    line --> item
    borrowed --> booking
    givenback --> borrowed
    followup --> booking
    statuschange --> booking
    bookingchange --> booking
    booking --> customer
    booking --> venue
    item --> category
    countchange --> item
    countchange --> godownplace
    pricechange --> item
    namechange --> item
    photo --> item
    details --> business
    membership --> user
    signincode --> user
    godownplace --> branch
    branch --> business

    staff -.-> user
    work -.-> staff
    work -.-> booking
    wages -.-> staff
```

| Record | App | Branch | What it holds |
|---|---|---|---|
| Business | `businesses` | | The rental business |
| Branch | `businesses` | | A separate unit of the business, with its own godowns. One today |
| Godown | `businesses` | Yes | A storage place. One today |
| User | `users` | | A person who signs in. Belongs to no business: their membership does |
| Membership | `users` | Yes | A user's place in the business, with their role (`docs/rules/roles.md`), and when they were last here. Turned off, never deleted |
| Business details | `users` | | What the papers print about the business. Each save is a new row, with who made it, so an old bill keeps the details of its day (PAPER-3) |
| Sign-in code | `users` | | A code that lets one device in, once: sent to an Owner's email, made by an Owner for one person, or made by the developer to give an Owner by phone (`docs/rules/sign-in.md`). Belongs to a user, not to a business |
| Category | `stock` | | A group of items, with its sign and its place in the order. Four today |
| Item | `stock` | | One type of thing rented out: its name, rent and purchase price. Its pieces are counted per godown |
| Item photo | `stock` | | An item's one photo in two sizes, never read with the item itself (ADR-0022). A new photo takes the place of the old one |
| Price change | `stock` | | One change of a rent or a purchase price: what it was, what it is, who and when |
| Name change | `stock` | | One new name of an item: what it was, what it is, who and when |
| Count change | `stock` | Yes | One change to the pieces of an item in a godown: how many in or out, why, who and when. A charged piece writes one too, so the pieces owned are the sum of these rows |
| Customer | `customers` | | An event company or a direct party, with a phone number. One that was typed twice keeps a link to the right one, with who put them together and when (CUST-8) |
| Venue | `bookings` | | Where events happen, with its map link, typed once. A customer's own home belongs to that customer |
| Booking counter | `bookings` | Yes | The last number given in a branch. Locked while a new one is taken |
| Booking | `bookings` | Yes | From the estimate to the final bill: its number, the customer, the venue, the event details with the setup, loading and expected back times, the site manager's name, the contact at the venue, the note, what is for the godown, and the status |
| Booking line | `bookings` | Yes | The pieces of one item on a booking, how many of them have gone Out, and the rent saved when it was added, so a later rent change never changes it |
| Borrowed item | `bookings` | Yes | An item taken from another event group for one booking: its pieces, how many have gone Out, its cost to us and its rent |
| Follow-up | `bookings` | Yes | When to call the customer back about an estimate, and what was said |
| Status change | `bookings` | Yes | One row per change of a booking's status, with who and when. A cancel keeps its reason |
| Booking change | `bookings` | Yes | One row per change to a saved booking: what it was, what it is, who and when |
| Sheet print | `godown` | Yes | Each print of a Loading Sheet: for which trip, its copy number, who, when, and a mark of what it held, so an older paper is caught |
| Out | `godown` | Yes | A load leaving the godown: who, when, and the pieces loaded on each line. A second trip is a second Out (`docs/MODULES.md`, point 11) |
| Return check | `godown` | Yes | The count of what came back: on each line, the pieces sent, back and broken. Counted again, the one before is kept and marked |
| Gone pieces | `godown` | Yes | Pieces of one line from a return check, of an item or of a borrowed item, missing or broken, with the price of one that day. Written once: how many are open now is worked out from it and its steps (`gone_now()`) |
| Step of gone pieces | `godown` | Yes | What happened to them after the count: came back whole or broken, charged on the final bill, or found after it; how many, who and when. One that was undone is kept and marked |
| Price of a borrowed piece | `godown` | Yes | What one piece of a borrowed item costs when it is missing or broken: who typed it and when. The newest one counts |
| Given back | `godown` | Yes | Pieces of a borrowed item given back to their owner: how many, who and when. One row each time. It is here and not in `bookings`, because only the return check knows how many came back |
| Extra charge | `bills` | Yes | One typed total for a booking: transport, loading and unloading, washing, setup, or service staff. It can change until the final bill, which keeps its own copy |
| Bill counter | `bills` | Yes | The last number given to a final bill in a branch, in one financial year. Locked while a new one is taken |
| Final bill | `bills` | Yes | Its number, per branch and financial year, ready for GST bills later; its lines as they were printed; the customer, the event and the venue in words; the discount, the round-off, who made it and when; and its cancel, if any (ADR-0024) |
| Payment | `bills` | Yes | Money received for a booking, given back, kept after a cancel, or moved to another booking of the same customer: the amount, the date, how it was paid, and who recorded it. A mixed payment is one row per way. A wrong one is marked, never changed |

**Where Release 2 joins.** The `staff` app links down to Release 1 and
changes nothing in it:
- Staff: a person who works for the business, by type (monthly salary,
  daily wage, temporary), in a branch. Linked to a user when the person
  also signs in.
- Work on a booking: a staff member given work on a booking, as site
  manager, setup crew or service staff, matched against the service staff
  needed.
- Attendance and wages: who worked which event or day; wages, salaries,
  advances and payments to staff.
- A booking's real profit: its income, less its borrowed item costs
  (Release 1) and its wages (Release 2).
- The site manager's name typed on a Release 1 booking stays as it was
  typed.

## Inside every app: the same files every time

```
bookings/
├── models.py      the data
├── services.py    rules that CHANGE data (hold pieces, cancel, convert)
├── selectors.py   rules that READ data (lists, totals, availability)
├── forms.py       checks what was typed
├── views.py       thin: request, then form, then service, then response
├── urls.py
├── admin.py       only for the setup records allowed in the admin
├── permissions.py what each role may do in this app (ADR-0020)
├── templates/bookings/
├── static/bookings/
└── tests/
```

| You are writing | It goes in |
|---|---|
| a database table | `models.py` |
| anything that creates, changes or cancels data | `services.py` |
| what an upper app adds to a booking's page | `cards.py` |
| a query for a list, a total or availability | `selectors.py` |
| a check on what a person typed | `forms.py` |
| the handling of a page request | `views.py`, kept thin |
| a page address | `urls.py` |
| who may do something | `permissions.py`, asked with `@page`, `has_perm` and `perms` |
| a command for the developer | `management/commands/` |
| made-up records to try the system with | the command `demo`, in the lowest app that may use all it fills (`bills`). Its bookings, and what happened to each: `apps/bills/management/demo_bookings.py` |
| HTML | `templates/<app>/` |
| page-specific CSS or JS | `static/<app>/` |
| a component used by several pages | `templates/components/` and `static/` |
| a rule used by many apps (money, dates) | `core` |
| a test | `<app>/tests/` |

- **No business logic in signals.** Every change happens through an explicit
  service call.
- **No CSS or JS inside templates.** It lives in static files, which allows a
  strict Content-Security-Policy.
- **A part with more to it has a file of its own** beside these, named after what
  it holds, like `times.py` and `hand_overs.py` in `bookings`. The form of an
  estimate has two: `typed_booking.py` says what its boxes mean between two sends
  of the page, and `estimate_views.py` has its two pages. What the Overview reads
  is in `overview.py` in `home`.

---

## Shared rules

- **Dates:** India time, `timezone.localdate()`, never `date.today()`.
- **Money:** `Decimal` only, never `float`. One column and one box for every
  amount (`apps/core/money.py`, ADR-0028).
- **Counts:** pieces are whole numbers, typed in one box
  (`apps/core/pieces.py`).
- **Nothing is deleted:** a cancelled or changed record is kept and marked.
- **History:** record when things happen. A status change that matters
  (booked, out, back, recovered, billed, cancelled) keeps its time, as rows,
  one per change, never only the latest; each payment keeps its own date.
  Reports and Release 2 build on this history, and it cannot be filled in
  later.
- **Reasons:** every "why" (a count change, a cancel, a corrected payment)
  is picked from a fixed list in the code, with a note box for anything
  more. A list can be counted and checked; a typed reason cannot.
- **What a person typed** is tidied with `tidy()` (`apps/core/text.py`)
  before it is saved: extra spaces go, and so does what nobody can see. A box
  of several lines, like an address, uses `tidy_lines()`, and is a `LinesField`
  (`apps/core/forms.py`).
- **A photo or a logo:** its box is a `PictureFormField` (`apps/core/pictures.py`),
  which gives the picture itself, checked and the right way up. The file is
  never kept: the service makes new pictures from it (ADR-0022).
- **A paper** (`apps/core/pdf.py`, ADR-0023): its page shows a template, and the
  server makes the PDF from the same one. One PDF at a time in each process. It
  reads our own stylesheets and fonts, and the logo the page hands over from the
  database; any other address stops it.
- **Phone numbers** (`apps/core/phones.py`): kept in one form, like
  +919000000001, however they were typed; +91 is added when no country code
  is typed. So a search, a
  duplicate check and a WhatsApp link all work. How they look on screen:
  `docs/DESIGN.md`.
- **Saving once:** a page that makes a new record makes its key too, and puts
  it in the form's address. The service saves through `save_once`
  (`apps/businesses/services.py`), so a double tap, or a second try on a
  weak signal, gets the record saved first. The view looks for the key
  before it checks the form, because a repeat would fail the checks as a
  name already taken. A used key that comes with something else typed is an
  old page brought back by Back, or a second tab opened from the same link: the
  page says that it was not saved. The form of an estimate, which is long, then
  also comes back with everything typed in it, under a new key (BOOK-14). A
  change of a saved record, like Mark Out, has no new key: its service
  locks the record, looks at its state, and answers a repeat as done.
- **Saving only what changed:** a form of a saved record sends, hidden, what
  each box held when the page opened, and saves only what differs from it
  (`ChangeForm`, `apps/core/forms.py`).
- **Changes that decide a count or money** run in one transaction and lock
  the rows they read (`CONTRIBUTING.md`, Code rules).
- **Who gets in** (`apps/users/middleware.py`): each request finds the
  person's membership once, and puts `request.business`, `request.branch` and
  `request.membership` on the request. Then the page's mark, `@page`, says who
  may open it. A page with no mark is refused to everyone.
- **A server's own settings** (`config/settings/production.py`, ADR-0026): what
  differs between servers comes from environment variables, named in
  `render.yaml`. Its log says where the code broke and never an error's own words,
  which can hold what a person typed (`config/logs.py`).
- **An error is told to Sentry** (`config/errors.py`, ADR-0027), only on a server
  that has its address. What goes out is a short list: where the code broke,
  never whose data it was.
- **Safe defaults** (`config/settings/base.py`): every page needs sign-in,
  unless marked `@login_not_required`; a page shown to a signed-in person is
  never kept by the browser (`apps/users/middleware.py`), except an item's
  photo, whose view is marked `@kept_by_the_browser` (ADR-0022) and whose answer
  holds no cookie; a strict Content-Security-Policy, with no inline script or
  style.
- **What the site does not take** (`config/refusals.py`): a send of more than
  12 MB is refused before any of it is kept, whoever sends it, because Django
  writes a whole file to the server's disk before it asks who sends it. A form
  that cannot be read gets our own page. A form that was cut on its way, like on a
  phone that lost its signal, counts for nothing: Django alone would take half an
  amount as the whole one (`whole_sends_only()`, around the app in
  `config/wsgi.py`).
- **A visitor's session** ends after a day, and a signed-in one after 30
  (`apps/users/sessions.py`, SIGN-25, SIGN-41).

---

## Decisions: where each one is

The open decisions of the first plan each have their ADR now
(`docs/adr/README.md`). Each is Proposed until its own Status line is true, which
for some takes more than its code, like a try on the client's phones.

| Question | Answer |
|---|---|
| The business base | ADR-0014 |
| Sign-in and roles | ADR-0019, ADR-0020 |
| Availability: by time, read from the bookings, two saves meet at the items | ADR-0013, ADR-0021 |
| Item photos | ADR-0022 |
| The Loading Sheet and every other paper | ADR-0023 |
| Change history, for money and the rest | ADR-0024 |
| Browser tests | ADR-0025 |
| The money column and its box | ADR-0028 |
| Hosting, static files, backups | ADR-0026 |
| Errors and uptime | ADR-0027 |

Still open, until something needs it: **per-business settings.** Each will
live beside the rule that uses it, in its app, one row per business; with no
saved row, the default in the code applies. A setting acts at the moment of
an action, never on saved records.
