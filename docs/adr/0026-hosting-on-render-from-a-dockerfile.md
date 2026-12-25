# 0026: Hosting: Render in Singapore, from a Dockerfile in the repo

**Status:** Proposed (2026-12-23). The files are built and tried in CI since
2026-12-24. Accepted when the client agrees to the host and its cost, and
staging runs there.

## Context

- One small app, one PostgreSQL 18 database, a few people in Kerala, and one
  developer with no time to care for a server
  (`docs/ARCHITECTURE.md`, open decision 3).
- A lesson of an earlier project: deploy settings lived only in the host's
  dashboard. Everything about deploying lives in the repo.
- The papers need Pango on the server (ADR-0023), so the host must run our own
  image.
- Compared on 2026-12-23, by price, region, backups and PostgreSQL 18: Render
  (Singapore), DigitalOcean App Platform (Bangalore), Railway, Fly.io, and a
  small server of our own. Render was the cheapest found with a database that
  can go back to any moment of the last days, runs migrations before traffic
  moves, and is described by one file in the repo.
- The cost on that day: about 16.50 US dollars a month for production, and
  about 13.30 more while staging is on.

## Decision

- **Render, in Singapore,** described by `render.yaml`. The second choice is
  DigitalOcean in Bangalore, if memory runs short or the client wants the
  data in India.
- **Our own `Dockerfile`,** with the same Python and the same locked packages
  as the laptop and CI. So any host that runs an image can take over. The laptop
  has no Docker (ADR-0004), so CI builds it and tries it as the host will: with
  the commands and the variables of `render.yaml` and the memory of its plan, up
  to a person who signs in and a paper that is made
  (`tests/image/try_image.py`).
- **Python and PostgreSQL come by the name of their version, and the two tools
  from another store (uv, rclone) by their digest too.** The makers of the first
  two build the same version again with Debian's security fixes, and each release
  takes them. Nobody has a good reason to change a tool behind its version.
- **gunicorn** serves the app: one process, sized for the smallest plan, with
  more threads than people, because a slow phone keeps one waiting while its form
  comes in. What needs much memory is done one at a time. Its log keeps a page's path, never what was searched for.
- **WhiteNoise serves the static files** from the app itself, compressed and
  with hashed names, so a browser keeps each one until it changes.
  The host compresses the pages.
- **Staging gets every merge to `main`** once CI is green, with made-up data
  only. **Production gets a release tag,** through a small job that calls the
  host (`.github/workflows/release.yml`). It sends only a commit of `main` that
  passed every check. The host has a second way: it deploys what changed in
  `render.yaml` at every merge. So a person turns Auto Sync off there once, and
  presses Manual sync with a release that changes the file (its first lines).
- **Migrations run before traffic moves.** Each one works with the version
  before it too: add first, remove one release later. So a rollback is safe.
- **`config/settings/production.py`** holds the security settings, and CI
  runs `check --deploy` on it.
- **The Django admin is off on the server** unless one setting turns it on
  for an emergency. So the developer's password page is not there to be
  tried, and no second sign-in library is needed.
- **Backups:** the host keeps every moment of the last days. A nightly job
  makes one more copy outside it, encrypted before it leaves, that nobody can
  delete for 30 days. A restore is tried before go-live, and each month.
- **That copy is made by an image of its own** (`deploy/backup/`), with three
  tools: PostgreSQL's own `pg_dump`, `age`, which locks the copy, and `rclone`,
  which sends it to any bucket that speaks S3. The server holds only the key that
  locks. CI makes a copy, brings it back into an empty database and compares
  every row (`tests/image/try_backup.py`).

- **What a person does at the host is in one page,** `docs/RUNBOOK.md`: the first
  set-up, a release, the way back, a restore, a day the system is down.

## Consequences

- Moving to another host is a new description file, not a new app.
- Prices, plans and rules of a host change. They are read again before
  go-live.
- The accounts, the domain, the card and the secrets are the developer's and
  the client's to make. No file in the repo holds one.
- Two new packages on the server: gunicorn 27.0.1 and WhiteNoise 6.12.0
  (looked up on 2026-12-24). gunicorn does not run on Windows, so the laptop
  keeps Django's own server.
- In CI the app held about 104 MB of its plan's 512 after one paper (measured on
  2026-12-24). A busy day, with photos and long papers, is measured on staging.
- The file that says what may go into the image names each folder
  (`.dockerignore`). A new one that the server needs must be added there.
- A deploy tells nobody that a new setting is missing until the new version does
  not start; the version before then stays. So CI starts each service with
  exactly the variables that `render.yaml` gives it.
