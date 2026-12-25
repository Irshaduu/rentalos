# Contributing

How work is done here.
What is planned: `docs/PLAN.md`. Structure: `docs/ARCHITECTURE.md`. Why: `docs/adr/`.

`ruff`, `pre-commit` and `pytest` are set up (ADR-0005), and CI runs every
check on GitHub (ADR-0006). **`main` is protected:** every change reaches it
through a pull request, and only when its required checks are green.

---

## The flow

1. A **branch**: `feat/<short-name>`, `fix/...`, `docs/...`, `refactor/...`,
   `chore/...`. Never a commit on `main`.
2. **Small commits**, each with its tests.
3. A **pull request** into `main`. Its template says why and what changed,
   and carries the definition of done.
4. **Rebase and merge**: GitHub merges by itself when the four required checks
   pass (auto-merge). The browser tests, in three parts, and the server's image
   do not stop a merge yet (ADR-0025, ADR-0026), so wait until they are green
   before turning auto-merge on. Each commit lands on `main` with its own checked
   message, in a straight line, and the branch is deleted.
5. On the laptop: `git switch main`, then `git pull`.

An **issue** is only for work that has to wait: a bug found, or a client
request for later. The pull request that does it says `Fixes #N`, which
closes the issue.

## Commit messages

[Conventional Commits](https://www.conventionalcommits.org/):
`type(scope): summary`, for example `feat(bookings): hold the pieces of a booking`

- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `ci`
- Summary: present tense, 72 characters or fewer
- Body: **why**, not what. The diff already shows what.

---

## Building a part: the loop

A part is one row of `docs/MODULES.md`, like Stock or Bookings.

1. **Rules:** list the part's rules into `docs/rules/<part>.md`, each with an
   ID, from the client's requirements and later answers; its words go into
   `docs/GLOSSARY.md`. A point the client has not settled is written with its
   default, marked to confirm. Release 1's rules are written; check the
   part's file once more before its code.
2. **Design:** each screen gets one design in the private lab before its code,
   and follows `docs/DESIGN.md`, How every screen is built.
3. **Plan:** a short written plan: models, screens, tests. For Release 1 the
   rules, `docs/DESIGN.md` and the stages in `docs/PLAN.md` are the approved
   plan.
4. **Build:** small commits on a branch, tests in the same commit.
5. **Check:** CI green; clicked through in a browser at phone, tablet and
   laptop widths; behaviour matches the rules.
6. **Merge:** rule catalogue updated; an ADR if a decision was made.
7. **Sign-off:** the client checks it on staging before it goes live. For
   Release 1 that comes after stage 4.

## UI lab

- **The design system** is the one lab in this repo, `design/lab/system/`:
  every token and component in every state, and the app's frame, the
  reference to check before writing a screen (ADR-0010). It stays. **Never
  imported by the app.** How to open it: `README.md`.
- **Each part's screens are sketched in a private lab,** outside this repo,
  before their code. A sketch has made-up data, and never enters this public
  repo as it is.
- The private lab uses the real base page, tokens and components, and follows
  `docs/DESIGN.md`. So a screen moves into the app with its template and its
  CSS, and a selector gives it the same context the lab gave it.
- A main screen gets one proposed design, with the reason it is recommended.
  A second design only when the developer asks for one; then one is chosen,
  or parts of both are combined. The developer approves each design.
- **A finished design reaches the repo in the pull request that builds its
  screen:** the screen rebuilt clean from the components, its decisions in
  `docs/DESIGN.md`, and one screenshot with its why in `docs/design/`.
- A small choice (one colour, one space) gets one version, changed if
  needed.

---

## Code rules

- **One implementation per rule.** Search before writing anything new.
- **One name per thing** (`docs/GLOSSARY.md`). The word on screen is the
  name in models, functions, files, addresses and docs. A new word goes in
  the glossary first.
- **Extract on the second use**, never before. No abstraction for one caller.
- **Code goes where `docs/ARCHITECTURE.md` says.** Views thin; rules in
  `services.py` (changes) and `selectors.py` (reads).
- **An app imports, and links its models, only to lower layers**
  (ADR-0007). A new app is placed on its floor in `pyproject.toml` in the
  same commit. No generic links (`GenericForeignKey`): PostgreSQL cannot
  guard them. Tests check all three (`tests/test_layers.py`).
- **Every model builds on `core`'s base model** (`apps/core/models.py`), so
  its key is a UUID7 that exists before saving (ADR-0008). To know if a
  record is saved, ask Django's `_state.adding`, never "is the key empty?".
  A test checks every model.
- **Every business model builds on `BusinessModel`**
  (`apps/businesses/models.py`), so each record belongs to one business
  (`docs/rules/businesses.md`, ADR-0014). The models left out are listed,
  with why, in `tests/test_business_records.py`.
- **Every new business model has a branch link, or a reason.** It builds
  on `BranchModel`, or sits on the short list in
  `tests/test_business_records.py`, with why. A test checks every model.
- **No query without its business.** A selector or service takes the
  business as its first argument, and its queries start with
  `Model.objects.for_business(business)`; a record with a branch goes on
  with `.for_branch(branch)`. Never a hidden current business. A query that
  truly cannot says why, on the line above (`# not for_business: ...` or
  `# not for_branch: ...`). A test reads every query in `apps/`
  (`tests/test_queries.py`).
- **A link from one business record to another carries `SameBusiness`**
  (`apps/businesses/constraints.py`), so PostgreSQL refuses a link to
  another business's record. Between two records of a branch it carries
  `SameBranch` too, and the target gets a unique (branch, id) pair. A link to
  a business, a branch or a godown is `on_delete=PROTECT`, so none is deleted
  while a record belongs to it. A test walks every link.
- **Every page needs sign-in, and its mark.** `@page("app.name")` names the
  one permission the page needs, or `@page(every_member=True)` opens it to
  every role (ADR-0020). A page with no mark is refused to everyone. A public
  page is marked `@login_not_required` instead, with a comment saying why.
  Each page has its row in the matrix (`tests/test_permissions.py`), typed by
  hand, in the same commit.
- **A page's menu row comes with the page:** one line in
  `apps/users/menu.py`, in each role's list, in the same pull request. The
  row asks the page's own mark, so it shows only to whom the page lets in.
- **A form holds only what its role may change.** A box is left out, never
  hidden (ROLE-9). A test reads every form.
- **A form that changes a saved record saves only what the person changed:**
  it is a `ChangeForm` (`apps/core/forms.py`), its service takes only
  `changes()`, and a test opens it twice. Two people with one record open then
  never undo each other's work. A box the template writes by hand writes its
  hidden opening value too, `{{ form.as_opened.<box> }}`.
- **A form's link field starts empty:** `queryset=Model.objects.none()`,
  filled in `__init__` from `for_business()`. A test reads every form
  (`tests/test_queries.py`).
- **Ask a permission, never a role:** `has_perm` in Python, `perms` in a
  template. Each app lists its own in `permissions.py`, with every role named
  one by one, and hands the list over from its `ready()`. A name never starts
  with `add_`, `change_`, `delete_` or `view_`: those are Django's. Tests read
  the code for both (`apps/users/tests/test_roles.py`).
- **What the site refuses before a page is asked lives in `config/refusals.py`:** a
  send over 12 MB, and the pages for a request that cannot be read. Those pages
  never look at the request: Django's own read its form again, and break on it.
- **A box that comes back hidden can hold anything.** What a page sent along, like an
  opening value or a key, is read as if a stranger wrote it: a value that cannot be
  gets the page again with a word, never an error.
- **A function that holds a sign-in code or a password carries
  `@sensitive_variables()`,** above `@transaction.atomic`, so an error report
  never shows it.
- **A business record is never deleted.** A cancelled or changed record is
  kept and marked, so past bookings and bills stay true, and staff and wages
  can be added to them later (`docs/MODULES.md`). The one exception is an
  item's old photo (STOCK-23). `BusinessModel` refuses every other delete.
- **A file a person sends is read only through a box of ours,** like
  `PictureFormField` (`apps/core/pictures.py`, ADR-0022), and is never kept or
  shown as it came. A list of items takes only a photo's key, `photo_key`,
  never `item.photo`, which reads its bytes.
- **A row that says what happened** (a count change, a price change, a status
  change, a line of a final bill) **is written once:** its model is
  `WrittenOnce` (`apps/businesses/models.py`, ADR-0024), and each of its links
  is `on_delete=PROTECT`. Nothing changes or deletes it; a wrong one is put
  right by a new row.
- **A payment is never changed in place.** Only the columns of its correction
  are ever written, once: by `correct_payment()`, or by `correct_taken()` for money
  that was given back, kept or moved (`apps/bills/services.py`). Its model refuses
  the rest. A query on payments says which rows it reads:
  `.counted()`, `.corrected()`, or both with a line above that says why
  (`# with corrected: ...`). A test reads every query for it
  (`tests/test_queries.py`): a corrected payment in a sum would count twice.
- **Nor is a final bill:** only its cancel is ever written, once, by
  `cancel_final_bill()`. A query on final bills says `.counted()`, `.cancelled()`,
  or `# with cancelled: ...`, and the same test reads it. Both models are a
  `MarkedOnce` (`apps/bills/models.py`).
- **What a final bill adds up to is worked out in one place,** `Sums`
  (`apps/bills/selectors.py`), before it is made and after: the page, the save, the
  Money card and the paper all ask there. A page that makes one sends the mark of
  the bill that the person saw (`Draft.mark`), and never a total to save.
- **Money that is given back, kept or moved is a row beside the payments,** written
  by `give_money_back()`, `keep_money()` and `move_money()` and corrected by
  `correct_taken()`, which marks both rows of a move. How much waits is asked in
  one place: `waits_on()` for one booking, `money_to_give_back()` for all of them
  (`apps/bills/selectors.py`).
- **A box that opens from Accounts leads back there:** its address ends in
  `?from=accounts` (`FROM_ACCOUNTS`, `apps/bills/views.py`). It is one known word,
  never an address, so nobody can send a person somewhere else with it.
- **A file for a spreadsheet writes every text through `_cell()`**
  (`apps/bills/accounts.py`), so a name like "=1+1" never starts a formula.
- **A booking has one card about money,** `bills/_money.html`. What is added to a
  booking's money is a row in it, and it still adds up downwards.
- **When a lower app needs an answer from the apps above it,** it keeps a
  `Sources` list (`apps/core/sources.py`, ADR-0021), and each upper app adds
  its function from its `ready()`. A source only reads.
- **Every money column is a `MoneyField` with its check in `Meta`, and every
  amount is typed in its box** (`apps/core/money.py`, ADR-0028). Money is
  `Decimal`, never `float`. `tests/test_money.py` reads every column and
  every form, and says what is missing. One that goes both ways, like a
  round-off, is `allow_negative=True`: it has no box, and its check says how far it
  goes each way.
- **A typed count of pieces uses `PiecesFormField`** (`apps/core/pieces.py`).
  Django's own box reads `4.0` as 4 and `1_000` as 1000. The same test reads
  every form for it.
- **A phone number is a `PhoneField` with its check in `Meta`, typed in
  `PhoneFormField` and shown with `|phone`** (`apps/core/phones.py`). A test
  reads every column for the check.
- **Every amount, count and date on a screen takes a style from
  `docs/DESIGN.md`** (Numbers and dates). No formatting code of our own. An
  amount inside a sentence that Python writes is `in_rupees()` (`apps/core/money.py`).
- **Dates use `timezone.localdate()`;** ruff stops `date.today()` and
  `datetime.now()`.
- **A service that changes stock, the pieces a booking holds, or money runs
  in one transaction** and locks the rows it reads to decide
  (`transaction.atomic`, `select_for_update(no_key=True)`, in the one order
  of ADR-0021). Two bookings saved at the same moment must never take the
  same pieces. Items are locked with `lock_items()`
  (`apps/stock/services.py`), before anything looks at what is available. A
  test reads every lock for `no_key=True` (`tests/test_queries.py`).
- **Locks are taken in one order, so two saves never wait for each other**
  (ADR-0021): customers by key, the booking counter, bookings by key, venues by
  key, items by key, the bill counter. A service skips the ones it does not need.
  A final bill and missing pieces have no lock of their own: the lock of their
  booking guards them. Customers are locked with
  `lock_customers()` (`apps/customers/services.py`). A new service gets its line
  in `test_avail_16_every_service_takes_its_locks_in_one_order`
  (`apps/bookings/tests/test_at_once.py`), or in the same test of its own app,
  as in `apps/godown/tests/test_at_once.py`. A service that writes a payment locks
  its booking first, with `lock_booking()` (`apps/bookings/services.py`), and
  reads the payments after it.
- **One place decides whether a booking may take its pieces:**
  `_refuse_if_short()` (`apps/bookings/services.py`). Every service that books,
  or asks for more, saves, and then goes through it inside its transaction. How
  short a trip is, is counted in one place too, `look_at_trip()`
  (`apps/stock/availability.py`): a page asks `look_at_bookings()` or
  `look_at_items()` (`apps/bookings/selectors.py`), and never adds up by itself.
- **What left the godown is written in one save, in two places:** the load as a
  row in `godown`, and the pieces that are out on the line in `bookings`
  (`lines_leave()` and `lines_never_left()`, `apps/bookings/services.py`). Only
  `mark_out()` and `undo_out()` call them. A test runs stories by chance and
  holds that the lines, the loads that count and what is held agree.
- **A service that looks at the clock takes `now=None`,** and with none it reads
  the clock after its lock. So a save that waited decides with the time it is
  then, and a test or the demo can give any moment.
- **A form that makes a new record never saves it twice:** its service saves
  through `save_once` (`apps/businesses/services.py`), and a record under
  another one names it as `parent` (`docs/ARCHITECTURE.md`, Saving once).
- **A locking query joins nothing:** no `select_for_update()` with
  `select_related()`. A save that waited for the lock would get the row as it
  is now beside the linked row as it was. Read the links after the lock. A
  test reads every query for it (`tests/test_queries.py`).
- **A balance, a total or what is available is worked out from its rows when it
  is read.** It is stored only when measured slowness needs it, with a test
  that it equals its rows.
- **A calculation rounds on purpose before it saves.** PostgreSQL rounds an
  extra decimal with no error.
- **A button that fills a box with a usual answer** gets the answer from the
  server, in `data-fill-with` (`static/js/fill.js`). JavaScript never works out
  an amount.
- **A box for a number is a text box with `inputmode`, never
  `type="number"`:** the mouse wheel can change a number box, and it sends an
  empty value for `2,950`. pre-commit reads every template.
- **Every text a person sees is marked for translation** (ADR-0009):
  `{% translate %}` in templates, `gettext_lazy` in Python.
- **No business logic in signals.** Every change happens through an explicit
  service call.
- **Business records are never in the Django admin.** It holds only the
  setup records listed in `tests/test_safe_defaults.py`, for emergencies. A
  business record changes only through its service, so every rule runs. The
  test fails for any other model.
- **Let PostgreSQL 18 guard the data** (ADR-0004). Before writing a model or
  a query, check what PostgreSQL 18 and Django can do in the database:
  constraints (unique, check, exclusion), generated fields, database
  defaults. Use one when it makes the data safer or the code simpler. Write
  it through Django in `models.py`, never as a trigger or a stored
  procedure, so the flow stays visible.
- **No CSS or JS inside templates**: no `style` attribute, inline `<script>`
  or `onclick` in any HTML; scripts come from static files. pre-commit
  checks it.
- **A colour is written only in `static/css/tokens.css`.** Every other file
  uses its token (ADR-0010). pre-commit checks it.
- **What is picked, done or now never shows by a background or a shadow alone.**
  Windows' high contrast takes both away, so it gets its lines in a
  `@media (forced-colors: active)` block of the same stylesheet, with the system's
  `Highlight` colours. `tests/e2e/test_everyone_can_use_it.py` looks at the usual ones.
- **A style that no page uses goes,** with its example in the lab: every phone would
  load it. A test finds it (`tests/test_base_page.py`).
- **A size in px or rem is written only in `static/css/tokens.css`**
  (ADR-0010), except 1px and 2px lines and media query widths. pre-commit
  checks it outside `design/lab/`.
- **The server decides; JavaScript only shows** (ADR-0011). htmx 4 for
  server calls: mark inherited attributes with `:inherited`, use the htmx 4
  event names, and no `hx-on`, `js:` values or trigger filters. JS modules
  hold no business rules and work out no money or availability.
- **A box is one template and one address:** it extends `box_page.html`, its
  view answers with `render_box()` (`apps/core/htmx.py`), and a link with
  `hx-get` and `hx-target="#box"` opens it over the page. With no script the
  same link opens it as a page. Its form has `method` and `action`, and the
  same address in `hx-post`. A refused form answers 422 with the box again;
  a saved one answers `whole_page_to()`, or the next box in its place. Then
  `HX-Trigger` tells the page under it to ask for its list again, as Stock does
  (`apps/stock/views.py`). That list has `hx-swap="innerMorph"`, or Safari jumps
  to the top of the page, and its answer brings a new key for the page's own Add
  button. A `<details>` in it stays open or shut as the person has it (`morphIgnore`,
  `templates/app.html`). What was saved is said with Django's messages: a box
  shows them itself. A form that is not the end of its box stands in a part
  marked `data-notice-place`, so the notice of a send that did not go shows
  there. An address that only saves sends a GET to a page that shows something. When a
  box takes the place of another, `static/js/box.js` puts the keyboard on its title.
- **A form that asks a question before it saves** is sent to its own page, and the
  answer opens the box over it with the header `HX-Retarget`, as the final bill
  does (`apps/bills/bill_views.py`). A wrong box then comes back in the form, and
  the busy button guards the ask too. The box holds what was typed, and only it has
  the address that saves.
- **A search finds by `is_found()`, and a name that was typed twice by
  `nearly_same()`** (`apps/core/searches.py`), so every list finds a word and a
  phone number in the same way.
- **An ask while a person types only shows.** It answers before anything looks
  at the form's key, because the last one can come after the form is saved. A
  save never trusts that its answer was seen: a warning the person must see
  first is checked again in the service, under its lock (`LeavesShort`,
  `apps/stock/services.py`).
- **A long form keeps nothing on the server until it is saved.** Every button of it
  sends the whole form with what it asks in `do`, and the answer never brings back
  a box that somebody may be typing in, nor takes the keyboard from a person who went
  on to another box. Its asks wait for each other
  (`hx-sync="...:queue all"`), and each one sends the form as it is when it leaves
  (`apps/bookings/static/bookings/estimate_form.js`): htmx reads the form at the
  tap, so without that an item just added would be missing from the save. A
  button there may get a second tap after its first answer: that one changes
  nothing that is typed.
- **A form that takes long to fill asks before it is left:** `data-ask-leaving` on
  the form, `components/leave_card.html` and `static/js/leaving.js`. A search box
  counts for nothing.
- **What is typed where the signal is weak stays on the device until it is saved:**
  `data-draft` on the form names the draft by a record's key, never by a name, and
  `data-draft-of` says what it was typed about (`static/js/draft.js`). The view
  that saved the form says so with the header `Draft-Saved`, and only then the
  draft goes. The return check is the one that needs it.
- **A form's first button is what Enter presses.** Where that would save too early,
  a button that nobody sees stands first and only looks again (`.enter-button`).
- **A script sends a form with `requestSubmit()`, never `submit()`,** which
  goes past the busy button (`static/js/busy.js`).
- **A JavaScript module is an ES module** in `static/js/` (or an app's
  static folder). Its rules are plain functions, tested with Node's own
  test runner in `tests/js/` (ADR-0018); it touches the page only in a
  browser.
- **A paper is one template,** `<article class="paper">` with
  `components/letterhead.html` at its top (ADR-0023). Its page extends
  `paper_page.html`, and its file is `pdf_answer()` (`apps/core/pdf.py`): both
  get the same context, from one selector. It takes its classes from
  `static/css/paper.css` alone, which asks for no font feature (each one keeps some
  of the server's memory for good), shows an amount with `"2g"`, and gets its logo
  through `letterhead_files()`. `tests/test_papers.py` reads every paper. Its
  own test reads the amounts it prints (`apps/core/tests/paper_reader.py`),
  because only that shows an amount rounded to whole rupees (PAPER-5). A paper
  that keeps when it was sent counts a tap, never the ask of a phone that makes
  the file ready: `was_tapped()` for Download and Print, and `sent_address` for
  Share, as the estimate does (`apps/bookings/views.py`).
- **A paper whose every print is kept has its buttons in a form,** as the Loading
  Sheet does (`apps/godown/templates/godown/loading_sheet_page.html`). The form saves
  the print and then leads to its file. It carries `data-answers-beside`, so its
  button is soon free again (`static/js/busy.js`), and a phone asks for the file only
  at the tap. `data-last-print` lets `static/js/paper.js` bring the open page up to
  date after a tap, with new addresses, so the next tap is a print of its own. Its
  page also has a `paper-instead` line, for the browser's own print.
- **A paper that carries no money has a test that looks for it,** with a marked amount
  in every money column of the booking (`apps/godown/tests/test_loading_sheet.py`).
- **An icon comes from the sprite, through `{% icon "name" %}`**
  (ADR-0016): only the icons we use, each copied from the pinned Lucide
  release. A test checks that every icon asked for is there.
- **A file from outside the repo (a font, htmx) is kept as it was
  checked:** a test holds its SHA-256 (`tests/test_safe_defaults.py`).
- **A setting a server needs is an environment variable, with its line in
  `render.yaml`** under every service that starts the app (ADR-0026). CI starts
  the server's image with exactly those. A new folder the server needs gets its
  line in `.dockerignore`.
- **A static file is named in one piece,** `{% static 'css/base.css' %}`: on a
  server its name carries a hash, and a name with no file stops the page. No
  module imports another one, because the hash is not put there. Tests read both
  (`tests/test_production.py`).
- **A log line holds a record's key,** never a name, a phone number, an email or a
  code (ADR-0027). A line written with `logger.error()` or `logger.exception()`
  is told to the developer at once, so it is only for what they must look at.
- **An error report holds only what `config/errors.py` names.** Whoever adds to
  that list, or updates the library, reads `tests/test_errors.py` first.
- **Every page works on the oldest devices named in `docs/DESIGN.md`** (Devices and their
  users). Before you use a new part of CSS, HTML or JavaScript, look up its first version at
  MDN. A newer one needs an answer for the older ones, at one place: a second value in
  `@supports not` in `static/css/tokens.css`, or a few lines of JavaScript.
  `tests/test_old_browsers.py` holds the ones we have.
- **A place that an answer of the server fills is hidden first, and shown by `:has()`,** like
  `.found-place` in `bookings.css`. Never the other way round: Safari before 18.2 does not look at
  `:not(:has())` again when something came, so it stays out of sight. A test reads every style for it.
- **Delete code; never comment it out.** Git remembers.
- **No dead files, no experiments on `main`.**
- **Every new dependency needs an ADR.**

## Migrations

They run before a release takes over, while people still work in the version
before, and a rollback puts that version back on the new tables (ADR-0026,
`docs/RUNBOOK.md`). So from the first real data on, **each migration also works
with the version before it: add first, remove one release later.**

- **A new column is `null=True` or has a `db_default`.** A plain `default` is
  not enough: Django takes it out of the database again, and then the version
  before can save no new row.
- **A column or a table goes in two releases.** The first takes it out of the
  models only (`SeparateDatabaseAndState`), when it may be empty or has a
  `db_default`. The next one takes it out of the database.
- **Nothing is renamed or gets another type in place.** Add the new one, fill it,
  use it, and take the old one out as above.
- **A new constraint comes one release after the code that keeps it,** when a
  query has shown that no saved row breaks it.
- **Rows are changed in a migration of their own,** with the models from
  `apps.get_model()`. It can run twice with no harm, and no error of its own
  names a customer.
- **A migration that is on `main` is never edited.** A wrong one is put right by
  the next.
- **Read what it does before the review:** `uv run python manage.py sqlmigrate
  <app> <number>`. It runs on staging before the release, and one that changes
  many rows runs on a copy that was brought back too.

## Tests

- **Every rule has a test**, named after the rule it protects, and linked to
  its rule ID.
- **Test the invariant, not the implementation.** For example, the available
  pieces of an item never go below zero, or a balance adds up from its
  payments.
- **A rule is tested at its service or selector.** A page test checks only
  the page's wiring and who may open it.
- **A count that two people can change at once is also tested at once:** two
  saves at the same moment meet at a lock, and the count is never wrong.
  `at_once()` (`apps/core/tests/at_once.py`) runs them, and `wait_for_a_lock()`
  there sets their order.
- **A new part adds its records to the made-up business** (the command
  `demo`), through its services, so every screen can be tried on any machine.
  A second run never changes what is there. Its days are counted from today, and
  what happened to a booking is a step with its own `now`, done in the order of
  time (`apps/bills/management/demo_bookings.py`). So it works at any moment, and
  its test runs it at a few. A new kind of step is a small record there, and its
  line in `STEPS` (`demo_work.py`).
- **A longer list never means more queries.** Every page says in
  `tests/test_query_counts.py` whether it shows rows, and one that does is
  opened with a few and with many. No page makes more queries than the limit there.
- **A list that every event of the business makes longer is never drawn at once.** It
  shows the newest part, and a button brings the next one, as on Bookings (BOOK-26).
  The items and the customers are drawn whole: both grow slowly, and a person looks
  there for one name.
- **No page is heavier than its limits** (`tests/e2e/test_page_size.py`): what a phone
  loads the first time, and the photos beside it. A new page gets its line there, and
  so does a box that brings a file of its own. A change that passes a limit, or the one
  for queries, makes the page lighter, or raises the limit and says why in its pull
  request.
- **A page whose address holds a record's key says so in
  `tests/test_permissions.py`,** which then asks it for a record of another
  business: always "not found".
- **Every page is also asked with a POST, for each role,** in the same file, and
  with no safety code (CSRF). `tests/test_doors.py` opens every page as each role
  and holds that every link and form on it leads to a page this role may open
  (ROLE-8). Both find a new page by themselves.
- **`transaction=True` only when a test needs a real commit.** It empties
  every table after each test, so it is slow.
- **What changes the stock, the pieces that are held or money joins the test of
  random stories** (`apps/bills/tests/test_any_story.py`): one method for the
  step, and its place in `USUAL`. After every step it counts the stock, the holds
  and the balances by hand from their rows.
- **Factories, not hand-made fixtures:** factory-boy, one `<Model>Factory`
  per model in its app's `tests/factories.py` (ADR-0015). Every business
  model needs one, for the leak test; a record with a branch builds its
  factory on `BranchRecordFactory` (`apps/businesses/tests/factories.py`).
- **Browser tests** (`tests/e2e/`, ADR-0025) run on their own, and only for
  what a browser shows: a box, a second tap, no internet. A new part adds the
  flows it builds. A rule is still tested at its service. Before a test types
  in a box that asks the server meanwhile, it waits with `listening()`
  (`tests/e2e/conftest.py`). They run on the real day, so none of them names a month,
  a year or a bill's number: a week from today can stand in the next month, and on
  1 April the numbers begin again. How to run them: `README.md`.
- **One booking runs through the whole system** (`tests/e2e/test_whole_journey.py`),
  each step by the role that does it. After each step it reads the same pieces and
  rupees on each page where they changed, a day's and an event's box too. It moves the
  site's clock from day to day. A new page that shows a booking's pieces or money gets
  its words in `everywhere()` there.
- **Every page is measured for every role** (`tests/e2e/test_every_page.py`),
  light and dark: contrast, 44 pixel taps, sideways scroll, figures and
  buttons on one line, ids used twice. It finds a new page by itself, and
  opens the first box of each kind over it. A box that differs from the first
  one, and what shows only after a form is sent, get a line there.
- **A test that a figure is nowhere on a page** takes the digits off first that stand
  there by chance, with `without_random_digits()` (`apps/core/tests/page_reader.py`). A
  record's random key holds any short figure one day.
- **No test leans on another one,** or on a file or a port they share: CI runs
  them side by side (ADR-0029). A file goes in `tmp_path`.
- **A failing test means the code regressed.** Fix the code, not the test.

## Docs

- **One fact, one home.** Link; never repeat.
- **A map is drawn in Mermaid,** which GitHub shows as a picture. Its
  `-->` links are code, not arrows in a sentence.
- **A plan task is one line, in the step that does it.** Its detail lives
  in its home doc.
- **No hand-written counts.** Generate them or leave them out.
- **Docs say what is true now.** History lives in git and in ADRs.
- **An ADR for every decision that is hard to undo.** The format is in
  `docs/adr/README.md`.
- **Re-check a plan when its building starts.** An ADR, plan task or design
  written earlier is checked again against what changed since and against
  the whole system: is there now a simpler, safer or more stable way? The
  check fits the item: one line for a small task, full pros and cons for an
  ADR, a design or a rule. It ends in a decision: keep, change or drop. A
  Proposed ADR is edited; an Accepted one is replaced by a new ADR. Scope
  can wait; quality never does.
- **Plain, natural English** in docs, screens and commit messages. Short
  sentences, everyday words, no em dashes, arrows or decorative symbols.
  pre-commit checks it.
- **Written so another developer could take over.**
- **A guide in `docs/guides/` is one page for one role,** in the words of the
  screen: bold there means a word that stands on a screen just like that, and
  nothing else. So a button that gets a new word needs it in the guides too.
  `tests/test_docs.py` holds that, and that every link of a doc leads somewhere.
- **What the people who use the system will notice gets a line in
  `CHANGELOG.md`,** in the same pull request, in their words.
- **A picture in the docs shows only the made-up business** of the command `demo`,
  with few colours, so it stays small.
- **No client names, customer data or personal details anywhere in the
  repo.** A test phone number is plainly fake, like 9000000001.

---

## Definition of done

The checklist lives in the pull request template
(`.github/pull_request_template.md`), so every pull request carries it.

## Never commit

- `.env` or any secret
- Real customer data, the client's own photos, database dumps, backups
- Logs, build output, caches
