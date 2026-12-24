# CLAUDE.md

**RentalOS** runs an event equipment rental business: stock, what is
available on every date, estimates and bookings, the godown's loading and
return, final bills and payments.

## Status

**Release 1 is being built in four stages: stages 1 and 2 are
built, and stage 3 has begun** (`docs/PLAN.md`, The four stages). The setup, the business base, the page
base, users and roles, Stock, the pages of Bookings and the Godown's timetable, Mark
Out, the Loading Sheet, the delivery list, the return check and the Missing & Damage bill are built: each role signs
in with a code and lands on Home, the Owner has the Users screen and Business details, and the menu
has Home, Availability, Bookings, Accounts, Godown, Stock and the Overview. The office makes, copies and changes an estimate or a booking in one form,
and sends an estimate as a paper, a booking's payments are taken on its page, its
final bill is made, printed and cancelled, and Accounts lists the money work that waits.
Every part's rules, every screen's design and every open decision are written. The Django project exists (`manage.py`, `config/`) with
code checks, tests and CI. The apps so far: `core` (the base model, the icon
tag, money and pieces, phone numbers, reading a photo, the paper tool, Indian formats, typed text, what a
search finds, the answers to htmx, and the list of sources), `businesses` (the business, its branches and
godowns, the base of every business record, the base of a row written once,
and saving once), `users` (the user, the roles and their permissions, the
menu, the sign-in codes and pages, the guard of every page, the Users
screen, and the business's details for the papers), `stock` (items, their
counts, prices and photos, what is available, and the Stock pages), `customers`
(the customers), `bookings` (the venues, the records and rules of estimates
and bookings, their list, the page of one, the form that makes and changes them,
the estimate's paper, and the customers' pages),
`godown` (the timetable, the Loading Sheet and the delivery list, a load that goes Out, the return check,
what is missing, broken or borrowed, with its bill, and the command `demo`, which fills a database with a made-up
business), `bills` (the extra charges, the final bill with its paper, the payments, their
corrections, money to give back, Accounts, and the Money card of a booking's page) and `home` (the pages that
look across every part: Home with the month calendar, the box of an event and of a day, Availability,
and the Owner's Overview).
The design system is in `static/`, with its lab in `design/lab/system/`; the
base page, the app's frame, its shared components and the state pages are in
`templates/`. What a server needs is in the repo too, tried in CI, and no server runs yet:
the image (`Dockerfile`), the servers as code (`render.yaml`), their settings
(`config/settings/production.py`), the release, the nightly copy of the database
(`deploy/backup/`, ADR-0026), and the reports of errors, with no customer data in them
(`config/errors.py`, ADR-0027). Run every command through `uv run` (see `README.md`). Every new
dependency needs an ADR first.

## The documents: each fact has one home

| Document | Answers |
|---|---|
| `docs/PLAN.md` | what we build, in what order, and **where we are now** |
| `docs/MODULES.md` | what the system does, part by part, and when each is built |
| `docs/SCREENS.md` | every screen: who opens it, how screens link, and each role's menu |
| `docs/ARCHITECTURE.md` | how the code is organised |
| `docs/DESIGN.md` | how screens look and behave; read it before any UI work |
| `docs/GLOSSARY.md` | the one name for each thing, on screen and in code |
| `docs/rules/` | each part's rules, with IDs; read the part's file before building it |
| `docs/adr/` | why each big decision was made |
| `docs/RUNBOOK.md` | what the developer does on a server, from the first set-up to a bad day |
| `CONTRIBUTING.md` | how work is done here |
| `../CLAUDE.md` | private context (client, developer, working style); outside git, loaded automatically when present |

**Before anything else:** if the private context from `../CLAUDE.md` is
not already in your context, read that file first.

The repo documents are loaded below, so every session starts with them:

@docs/PLAN.md
@docs/ARCHITECTURE.md
@CONTRIBUTING.md

## The client's requirements

The client's requirements, from the meeting of 20 Nov 2026, are kept
privately, outside git (`../private/REQUIREMENTS.md`), because they name real
people and businesses. What is built from them lives in this repo: the parts
in `docs/MODULES.md`, the words in `docs/GLOSSARY.md`, and each part's rules
in `docs/rules/`. These win over the private file.
