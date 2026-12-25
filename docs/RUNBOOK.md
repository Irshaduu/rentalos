# Runbook

What the developer does on a server, step by step. Why it is built this way:
[ADR-0026](adr/0026-hosting-on-render-from-a-dockerfile.md).

**In a hurry:**

| What happened | Go to |
|---|---|
| The site is down, or shows errors | [The system is down](#the-system-is-down) |
| It broke just after a release | [Back to the version before](#back-to-the-version-before) |
| Data is lost or spoiled | [Bring the database back](#bring-the-database-back) |
| The host's email says that `rentalos-backup` failed | [The nightly copy failed](#the-nightly-copy-failed) |
| An Owner cannot sign in, a phone is lost, a person leaves | [People and sign-in](#people-and-sign-in) |
| A password or a key got out | [A secret got out](#a-secret-got-out) |

**No server runs yet.** The commands were tried on a laptop or in CI. The steps at the
host and the other companies come from their own pages, read on 2026-12-24, and nobody
has walked them yet. The first set-up does that on staging: put right here what differs.
Another host changes the names of its pages and buttons, and `render.yaml`.

Three habits:

- A value that is secret is typed at the host by a person. It never goes into a file of
  the repo, a chat or a picture of the screen. Keep each one in a password manager.
- **The shell** below is the page Shell of the service at the host. When it says that it
  finds no `manage.py`, type `cd /app` first.
- Look twice at the name at the top of the page before a change: `rentalos` is the real
  one, `rentalos-staging` has made-up data only. At the real one press Save and deploy, never
  Save, rebuild, and deploy: that one can take code that is not released yet.

## What runs where

```mermaid
flowchart LR
    people["People's phones and laptops"] --> web
    github["GitHub: the code, CI"] -->|"each merge"| staging
    github -->|"a release tag"| web
    subgraph render ["The host, Render, in Singapore"]
        web["rentalos: the real site"] --> db[("rentalos-db")]
        cleanup["rentalos-cleanup, 02:30"] --> db
        backup["rentalos-backup, 02:00"] --> db
        staging["rentalos-staging"] --> stagingdb[("rentalos-staging-db")]
    end
    backup -->|"locked copy"| bucket["The bucket, at another company"]
    web -->|"sign-in codes"| mail["The mail sender"]
    web -->|"errors, no names"| sentry["Sentry"]
    uptime["The uptime monitor"] -->|"asks /health/"| web
```

The times are in India. Item photos and the logo are in the database, so a copy of the
database is a copy of everything.

## The first set-up

### The accounts

**This costs money and opens accounts, so the client sits beside you.** Seen on
2026-12-24: the real server costs about 16.50 US dollars a month, and staging about 13.30
more while it is on ([Render's prices](https://render.com/pricing)). The domain comes on
top. The free plans of the mail sender, Sentry, the bucket and the monitor are enough
today. Read every price again on the day.

Turn on two-step sign-in at each one, and on the Owner's own mailbox.

| Account | Whose | What it gives | Where that goes |
|---|---|---|---|
| The domain, at any seller | The client's | The site's name, like `app.example.com` | `ALLOWED_HOSTS` |
| [Render](https://render.com), the host | The client's, with their card | Its own name for each site, ending in `onrender.com` | `ALLOWED_HOSTS` |
| The same | | The deploy hook of `rentalos` | The secret `RENDER_DEPLOY_HOOK` at GitHub |
| A mail sender, like [Resend](https://resend.com/docs/send-with-smtp) | The client's | Its server, user name and key (Resend: `smtp.resend.com`, `resend`, an API key) | `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD` |
| The same | | The address the codes come from, like `codes@example.com` | `DEFAULT_FROM_EMAIL` |
| [Sentry](https://sentry.io), for errors | The developer's | The project's address, called [DSN](https://docs.sentry.io/concepts/key-terms/dsn-explainer/) | `SENTRY_DSN` |
| [Cloudflare R2](https://developers.cloudflare.com/r2/buckets/create-buckets/), the bucket. Never at the host | The client's | The bucket's name and its address | `BACKUP_BUCKET`, `RCLONE_S3_ENDPOINT` |
| The same | | A token's two parts | `RCLONE_S3_ACCESS_KEY_ID`, `RCLONE_S3_SECRET_ACCESS_KEY` |
| [UptimeRobot](https://uptimerobot.com), the monitor | The developer's | Nothing | It gets the address of `/health/` |

Render's free workspace has room for one person. So the client and you both keep its
password and its second step, or the client pays for a
[larger workspace](https://render.com/docs/team-members). Without a way in for you, you
cannot help at night.

The host's emails probably go to the address of that account, so to the client: its
[page about them](https://render.com/docs/notifications) does not say. So make a rule in the
client's mailbox now, that sends each email from Render on to you too.
[The real server](#the-real-server), step 5, tries it.

### Before the servers

1. Buy the domain. **A purchase is not taken back.**
2. At the mail sender, add the domain. It shows records (SPF and DKIM): type them where the
   domain's DNS is. Add one more there, a TXT record named `_dmarc` with
   `v=DMARC1; p=none`. Turn the tracking of opens and clicks off. It worked when the sender
   calls the domain verified. Then make two keys, one for each server. Another sender must
   take mail on port 587 (`config/settings/production.py`).
3. At the bucket's company, make a private bucket. In its settings, add a
   [lock](https://developers.cloudflare.com/r2/buckets/bucket-locks/) of 30 days, so nobody
   can change or delete a copy, and a
   [rule](https://developers.cloudflare.com/r2/buckets/object-lifecycles/) that deletes each
   one after 90. Then a [token](https://developers.cloudflare.com/r2/api/tokens/) with
   Object Read & Write for this bucket only. **Its secret part is shown once.** At another
   company than Cloudflare, change `RCLONE_S3_PROVIDER` in `render.yaml`.
4. On your own machine, install [age](https://github.com/FiloSottile/age) (Windows:
   `winget install FiloSottile.age`). Then, outside this folder, and on Windows in a new
   Git Bash window, not PowerShell: `age-keygen -o ~/rentalos-key.txt`. It prints a public
   key that begins with `age1`: that one goes into `BACKUP_RECIPIENT`. **The file opens every
   copy, and without it nobody can.** Keep it in two places, like your password manager and a
   printed page with the client. Never at the host.
5. At Sentry, make a project for Django and take its DSN. Both servers use the same one.
6. Make two secret keys, one for each `DJANGO_SECRET_KEY`, and keep both:
   `uv run python -c "import secrets; print(secrets.token_urlsafe(64))"`

### The servers

1. The host's account is the client's, and this repo is yours. So connect your own GitHub to
   it first: Account Settings, Account Security, Add credential, GitHub
   ([its page](https://render.com/docs/github)). Sign in to GitHub yourself, and under
   Repository access allow this repo only.
2. At Render: New, Blueprint, Connect this repo, branch `main`
   ([its page](https://render.com/docs/infrastructure-as-code)). It asks for every value of
   the table and the two lists above, for each service by itself. For `ALLOWED_HOSTS` type
   the name you expect: `rentalos.onrender.com`, `rentalos-staging.onrender.com`. No
   `https://`.
3. **Deploy Blueprint makes everything in `render.yaml` at once, and it costs money from
   now on.** The real server then waits, empty, until staging has passed.
4. **At once, on the Blueprint's Settings page: Auto Sync to No.** Otherwise a merge can
   change the real server (the first lines of `render.yaml`).
5. Open each service. It worked when Deploys says Live and `/health/` answers
   `{"status": "ok"}`. When it did not:
   - The name at the top of the service is another one than you typed: put `ALLOWED_HOSTS`
     right on its Environment page, then Save and deploy.
   - Otherwise read Logs. A missing setting says its own name.
6. In the workspace: Integrations, Notifications, Email, Only failure notifications. The
   nightly copy tells of a failure only this way.

### Prove it on staging

Each row is done once, on staging, before the real server is used.

Four decisions stay Proposed until then. When its proof is there, set each one to Accepted, in
its file and in [the list](adr/README.md):

- [ADR-0019](adr/0019-sign-in-with-codes.md), signing in: step 6.
- [ADR-0023](adr/0023-papers-made-by-the-server.md), the papers: step 6, the share and the print.
- [ADR-0026](adr/0026-hosting-on-render-from-a-dockerfile.md), the host: the client said yes to it
  and to its cost, and staging runs.
- [ADR-0027](adr/0027-error-tracking-without-customer-data.md), the errors: step 4.

1. **The name.** Give staging a name of the domain too, like `staging.example.com`. Add it
   to `ALLOWED_HOSTS` first, with a comma, Save and deploy. Only then: Settings, Custom
   Domains, Add Custom Domain, type the record it shows at the domain's DNS, Verify. In the
   other order the host takes the site for down.
2. **Made-up data.** In the shell: `uv run python manage.py demo --staging`. It prints a
   sign-in code for each role. The real server refuses it. The shell does not open:
   [its page](https://render.com/docs/ssh) says what an image needs. Put that right in the
   `Dockerfile` before you go on, because many steps here need the shell.
3. **A code by email.** In the shell, with your own email:
   `uv run python manage.py set_up_business "Mail try" "Me" me@example.com`. Sign in with
   that email. The code must land in the inbox, not in spam.
4. **An error arrives, with no customer data**
   ([ADR-0027](adr/0027-error-tracking-without-customer-data.md)). In the shell:
   `uv run python manage.py shell --command "raise ValueError('made up')"`. The report at
   Sentry says "ValueError" and "staging", and nowhere "made up".
5. **Nobody can write their own internet address** (SIGN-21). Set `CLIENT_IP_HEADER` to
   `CF-Connecting-IP` on the Environment page, Save and deploy. Then on your machine:
   `uv run python tests/image/try_address_limit.py https://staging.example.com`. When it
   says Good, type `ZZZZ-ZZZZ` on the sign-in page at once, from a phone on mobile data.
   - It says that the code does not work: right. Set it at the real server too.
   - It says that you have to wait: the header holds one address for everybody, and one
     stranger could keep all of them out. Leave it empty at both. Sign-in works with its
     other limits.
   - The script never says Good: leave it empty at both too.
6. **The client's devices.** Look at the version of each one first
   ([where](#each-device-before-the-first-day)). On their iPhone, over mobile data: sign in, share an estimate
   to WhatsApp, add a photo. Print a Loading Sheet on their printer. Look again after a
   week: still signed in ([ADR-0019](adr/0019-sign-in-with-codes.md)).
7. **Speed.** On a phone, open Home, Bookings, Availability and a paper, a few times each.
   When most of them take more than about a second, take a bigger plan for the
   **database** first, not for the site: that is what helped when it was tried
   ([ADR-0026](adr/0026-hosting-on-render-from-a-dockerfile.md)). Memory cannot be proved here: one that
   grows with each paper shows only after weeks. So it is looked at [each month](#each-month).
8. **A way back.** Do [Back to the version before](#back-to-the-version-before) once, and
   [Bring the database back](#bring-the-database-back) once, both on staging: at
   `rentalos-staging` and `rentalos-staging-db`, from the host's own days. Of
   [Point the app at another database](#point-the-app-at-another-database) do only steps 1,
   3 and 4. **Leave `rentalos-cleanup` and `rentalos-backup` alone:** they belong to the real
   server. Afterwards type the old database's values in again, delete the new one, and turn
   Auto-Deploy on again on the page Settings: a rollback turns it off.
9. **Slow senders do not stop the site.** On your machine:
   `uv run python tests/image/try_slow_senders.py https://staging.example.com`. Never at the
   real server while people work.
   It takes a minute or two and sends about 40 MB.
   - It says Good: the host keeps a form until it is whole, a long one too, and nobody waits.
   - It says that the site stopped: a stranger with no account can keep it from answering for
     as long as they go on. They read nothing, and nothing is lost. Ask the host whether it can
     keep a send until it is whole, open an issue, and tell the client before go-live. More
     `threads` in `gunicorn.conf.py` only make it a little harder.
   - It says that this proves nothing: try again from another internet connection.

### The real server

1. Its name, as for staging: `ALLOWED_HOSTS` first, then Custom Domains.
2. `CLIENT_IP_HEADER`, only when staging proved it.
3. The deploy hook: `rentalos`, Settings, Deploy Hook. Put it at GitHub as the
   [secret](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)
   `RENDER_DEPLOY_HOOK` of this repo. Then send the first [release](#a-release).
4. The nightly copy: `rentalos-backup`, Runs, Trigger Run. It worked when its log says
   `Kept rentalos-...` and the file is in the bucket. Then
   [bring that copy back](#on-your-own-machine) once.
5. **Let the copy fail once, on purpose,** or nobody knows whom the host tells. At
   `rentalos-backup`, Environment, type `none` as `BACKUP_RECIPIENT`, Save and deploy, then
   Trigger Run. The email must reach your own mailbox. Then type the public key in again (it
   stands in the key file too), Save and deploy, Trigger Run, and see `Kept` again.
6. The monitor: an HTTP check of `https://app.example.com/health/` every 5 minutes, that
   tells your phone. Try it: `rentalos`, Settings, Maintenance Mode on for some minutes.
7. The first business. In the shell, with the Owner's own email:

   ```
   uv run python manage.py set_up_business "My Rentals" "Anjali" anjali@example.com
   ```

   It says that the business is ready. It is never deleted, so look at each letter first.
8. The Owner signs in with that email. They fill Business details, with the logo, and add
   each person on Users. When a person is ready with their phone in hand, the Owner makes
   their code: it lasts 10 minutes. Give each one the guide of their role, from
   [docs/guides](guides/). The Accountant gets a code on
   [their own first day](#the-accountants-first-day).
9. The stock list. Make the file and try it on your own machine, as in
   [Load a stock list](../README.md#load-a-stock-list). To bring it to the server, type
   this in the shell, with the lines of the file in the middle:

   ```
   cat > /tmp/stock-list.csv <<'END'
   Name,Category,Pieces,Rent,Purchase price
   END
   uv run python manage.py load_stock /tmp/stock-list.csv anjali@example.com
   ```

   It says how many items it added, or names every wrong row and saves none. The photos
   are added in Stock, item by item.

Later, when https has worked all the time: `SECURE_HSTS_SECONDS` in
`config/settings/production.py` goes from an hour to a day after a week (86400), and to a
year after a month (31536000). A browser cannot be told to forget it.

## The day it goes live

Everything is on the server from the start, and the people begin in two steps. No part is
switched off in the app: a person begins when the Owner gives them their code.

| Step | Who begins | With | When |
|---|---|---|---|
| 1 | The Owner, Office Staff and the Godown Manager, all on one day | Stock, bookings, Availability, and every load out and back | [The first day](#the-first-day) |
| 2 | The Accountant | Payments, final bills and Accounts | [Their own first day](#the-accountants-first-day), agreed with the client: when the notebook and the system said the same for a whole week |

- **The office never begins without the godown.** A load that nobody marks Out, or that nobody
  counts when it is back, keeps its pieces, and soon Availability is wrong.
- **Until step 2, money goes as before:** payments in the notebook, final bills and Tally as today.
  No payment is typed, or half of the money would stand in each place. The Overview and Home show
  bills to make meanwhile. That is right: they wait for the Accountant.
- **The Missing & Damage bill comes from the system from step 1 on,** and the office sends it. It waits
  while a piece on it has no price, and the office may not type one. Until step 2 the Owner does: an
  item's purchase price in Stock, and what a borrowed piece costs on the booking.
- **The client wants everything at once?** Then both days are one day. The other order does not
  work, because a final bill is made from a booking.

### Each device, before the first day

Look at every phone, tablet and laptop that somebody will work with. The version stands here:

| Device | Where | It needs |
|---|---|---|
| iPhone, iPad | Settings, General, About: the line iOS Version | iOS 15.4 or newer |
| Android phone, tablet | Chrome, the three dots, Settings, About Chrome | Chrome 106 or newer |
| Laptop | Chrome, the three dots, Help, About Google Chrome | Chrome 106 or newer |

- Too old: update it first. An iPhone in Settings, General, Software Update; Chrome in the Play Store,
  or by itself on that page About.
- There is no newer version for it: an iPhone 6 and older, or an Android phone older than Android 6.
  That person needs another phone. The app says so itself, on a page of its own.
- An old one that works, like an iPhone 8 or a laptop with Windows 7, is always light, never dark. It
  gets no security updates any more, so tell the client: a newer one is better for the money pages.
- Then open the app on it, sign in, and open one box.

### The first day

Pick a quiet day when **no load is out** (BOOK-23 in
[the rules of bookings](rules/bookings.md)). Everyone has tried staging before.

1. Count the most used items in the godown, and put wrong counts right in Stock. Stock keeps all
   the pieces owned, so a load that is still out counts too: add its pieces to what you
   counted. Its booking (step 4) says that they are out.
2. Type every booking already promised, the nearest first, with Book now. An item that is not in
   Stock yet: add it there first, with its count and its rent. Money already paid waits in the
   notebook for the Accountant's first day. A rent that was promised lower than the list: keep it in
   the client's notebook with the booking's number, and take it off as a discount on the final
   bill. Never write it in the note of the booking, because the godown reads that (BOOK-19).
3. What customers still owe from earlier events is not typed in. It stays in the notebook and in
   Tally until it is paid, and the Accountant knows it: a balance in the system begins today
   ([point 27](MODULES.md#points-to-settle-with-the-default-we-use)).
4. A load is out after all: make its booking with the real days of its event, and the godown
   marks it Out at once. A day that has passed cannot be typed: take today, and write the
   real day beside the name of the event, because the final bill prints that name.
5. The page says that a booking is short: the notebook promised too much. Better today than
   on the day of the event. The client decides: other pieces, or borrowed ones.
6. The Owner opens Stock and types each purchase price that is named at the top as missing. The items
   added today are there too, because the office may not see that price. Without it, a missing or
   broken piece cannot be charged.
7. Read the next 8 days on the Godown page against the notebook, line by line. Then the
   busiest dates in Availability.
8. Make an export: `rentalos-db`, Recovery, Create export. The host keeps it for 7 days.

**The notebook runs beside it for the first weeks.** Each evening somebody compares the two
for the next days. A difference is told to the developer the same day.

### The Accountant's first day

1. The Owner makes their code. Look at the top of Stock: an item named there still has no purchase
   price. Type it before the first final bill.
2. **The payments first:** each one from the notebook, on its booking, with its real day. Also the
   advances of events that are still to come. After a final bill is made, no payment above its
   balance is taken.
3. A booking that was cancelled meanwhile takes no payment. Its advance stays in the notebook, given
   back or kept. Was it used for the customer's next booking? Then type it as a payment on that one,
   with its real day, or the system asks for that money again.
4. **Then the final bills:** Accounts, Final bills to make, the oldest event first. Look in the
   notebook for a rent that was promised lower than the list: what it is lower, for all its pieces, is
   the discount. A customer has a bill on paper already: type the same extra charges, discount and
   round-off, compare the total, and do not send it again. Write its new number beside the old one in
   the notebook.
5. Read Balance due in Accounts against the notebook, customer by customer. From now on each payment
   is typed on the day it comes.

## A release

At a quiet time agreed with the client, never while a truck is loaded or an event runs.

1. Staging has run this version, and you looked at what changed there. CI is green on `main`.
   `CHANGELOG.md` has a part with the new number and today's date, and what is new under it.
2. A new setting: type it at `rentalos`, Environment, Save only.
3. It changes the database: `rentalos-db`, Recovery, Create export, and wait until it is
   there.
4. Send it, with the next number:

   ```
   git switch main
   git pull --ff-only
   git tag v1.2.3
   git push origin v1.2.3
   ```

5. GitHub, Actions, Release turns green. It refuses a commit that is not on `main` or has
   not passed CI there, and says so. A yellow word about `RENDER_DEPLOY_HOOK` means that
   nothing was sent.
6. `rentalos`, Deploys says Live after some minutes. **When it fails, the version before
   keeps running.** Nothing is broken: read its log, and mend it by day.
7. `render.yaml` changed too: press Manual sync on the Blueprint now, while `main` still
   stands at this tag.
8. Look for ten minutes: sign in, open Home, a booking and one paper. Sentry stays quiet.
   Tell the client what is new, in the words of `CHANGELOG.md`.

## Back to the version before

When a release broke something people need. It takes less time than a repair.

1. `rentalos`, Deploys. Beside the last good one: Rollback, then Rollback to this deploy
   ([its page](https://render.com/docs/rollbacks)). The host keeps 5 old builds in the free
   workspace.
2. It worked when it says Live and the broken page works again.
3. By day: mend it on a branch, and send a new release. The host turns Auto-Deploy off after
   a rollback. At `rentalos` it is off always, because only a release tag may change it.

- **The database stays as it is.** Everything saved since the release is real. The version
  before works with it, because each migration is written for that
  ([Contributing](../CONTRIBUTING.md#migrations)). Never undo a migration at night.
- **A rollback also brings back the settings of that day.** If a secret changed since, or the
  app was pointed at another database, do not go back past that day: the old value would come
  back with it, and people would work in the old database.

## Bring the database back

**First ask if it is needed.** The app deletes no record: a wrong booking, count or payment
is put right on its own page. A restore takes everybody back to one moment, and what was
saved after it is lost. It is for a database that is broken, gone, or spoiled in many
places.

| From | Goes back to | Lost | Use it when |
|---|---|---|---|
| The host's own days | Any minute of the last 3 days, up to 10 minutes ago | What was saved after that minute | Always, if the host still has the database |
| The nightly copy | 02:00 of a night, for 90 days | Up to a whole day | The host's account or database is gone, or it was spoiled more than 3 days ago |

Neither one touches the database that is there: both fill a new one.

### From the host's own days

1. `rentalos`, Settings, Maintenance Mode on. Tell the client: write in the notebook.
2. `rentalos-db`, Recovery, Restore database
   ([its page](https://render.com/docs/postgresql-backups)). A new name, like
   `rentalos-db-2`. The last minute when all was well: look whether the form means India time
   or UTC, which is 5 and a half hours behind. Copy Existing Settings: Yes. Start Recovery.
   **The new database costs money too, until the old one is deleted.**
3. Wait until it says Available. Then
   [point the app at it](#point-the-app-at-another-database).

### From the nightly copy

1. Maintenance Mode on, as above. The host's account is gone: first make
   [the servers](#the-servers) again in a new one, with the old `DJANGO_SECRET_KEY`, so
   everybody stays signed in. Then give it [its name](#the-real-server) at the domain's DNS.
2. At the host: New, Postgres. Name `rentalos-db-2`, Database `rentalos`, User `rentalos`,
   region Singapore, version 18, the plan and the storage of `render.yaml`. **Leave none
   empty:** the host makes up its own Database and User then, they can never be changed, and
   `render.yaml` says something else. **It costs money.** The database that the Blueprint
   made does not do: it has tables already, and the script fills only an empty one.
3. On its page Info, Networking: only your own internet address. A new one is open to
   everybody.
4. Take the copy from the bucket, and bring it back as
   [on your own machine](#on-your-own-machine), without `createdb`. The five values of
   `PG...` come from the External ones on Info, and one more is needed:
   `export PGSSLMODE=require`.
5. Take your address out of Networking again, so the list is empty.
6. [Point the app at it](#point-the-app-at-another-database).

### Point the app at another database

1. From the new database's page Info, take the Internal values. Type them at `rentalos`,
   Environment: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. Save and deploy.
   Its deploy brings the tables up to date by itself. It fails, and its log says
   `OperationalError`: one of the five values is wrong. The version before keeps running.
2. The same five at `rentalos-cleanup`. At `rentalos-backup` they are called `PGHOST`,
   `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`. Save and deploy at both, before 02:00:
   otherwise the next copy is of the old database. Then Runs, Trigger Run at both, so a wrong
   value shows now and not at night.
3. **A phone that was signed out after that moment is signed in again,** and Users does not
   show it. Ask the Owner: was a phone lost or a person turned off since then? Yes, or
   nobody is sure: sign everybody out, in the shell, before anybody can come in.

   ```
   uv run python manage.py shell --verbosity 0 --command "from django.contrib.sessions.models import Session; Session.objects.all().delete(); print('Everybody is signed out')"
   ```

4. Maintenance Mode off. The Owner signs in, and opens Users: somebody turned off after that
   moment is on again. Turn them off. When you signed everybody out, the Owner makes a code
   for each of the others. Look at the newest bookings.
5. What was saved after that moment is typed again,
   [in this order](#after-a-restore-type-it-again).
6. **Do not press Manual sync yet: it would bring the old database back.** With the next
   release, `render.yaml` names the new one: under `databases`, and in every `fromDatabase`
   of the three services. A database's name can never be changed.
7. After a good week, delete the old one. **That cannot be undone.**

### After a restore: type it again

The numbers of estimates, bookings and final bills are given again, and a customer may hold a
paper with one. So do this before anybody makes something new.

1. **The stock first:** items added after that moment, and each changed count, rent and purchase
   price. Ask the Godown Manager, the Accountant and the office. Otherwise a booking does not
   find its new item, and a worn out piece is promised again. Leave out the pieces that a final
   bill charged: they go out by themselves in step 4. Then new people, and Business details.
2. **Estimates and bookings together, in the order of their old numbers:** they share one
   count. When Book now is refused, because pieces are short, press Save estimate: it keeps
   its number, and is booked in the next step. One whose day is over gets today as its day.
   A cancelled one, or a number that nobody
   knows, takes its place too: save an estimate and cancel it.
3. **The rest,** as after [a day the system was down](#afterwards-type-the-day-in).
4. **The final bills, in the order of their old numbers,** with the same extra charges,
   discount and round-off. One that was cancelled is made and cancelled again. Compare each
   number with the paper that the customer holds. The new bill has today's date, so send it
   to them.

### On your own machine

The same steps for the monthly try. You need age and PostgreSQL's own tools. On Windows
use Git Bash, not PowerShell, and type
`export PATH="/c/Program Files/PostgreSQL/18/bin:$PATH"` first. Save the copy outside this
folder.

```
export PGHOST=localhost PGPORT=5432 PGUSER=rentalos PGPASSWORD=... PGDATABASE=rentalos_restored
createdb
bash deploy/backup/restore.sh ~/rentalos-2027-01-15T203000Z.dump.age ~/rentalos-key.txt
```

- It worked when it says `Restored into rentalos_restored.`
- "is not empty": a database is there already. Nothing was changed. Take another name.
- It stops at the key: the file is not the one of this copy. It brings back everything or
  nothing, so the database is still empty.

To look into it on your machine, with `DB_NAME=rentalos_restored` in front of each command:
`uv run python manage.py migrate`, then `sign_in_code` with the Owner's email, then
`runserver`. To compare it with the real server, run this here and in the shell there:

```
uv run python manage.py shell --verbosity 0 --command "from apps.bookings.models import Booking; from apps.bills.models import Payment; print(Booking.objects.count(), Payment.objects.count())"
```

**It is the real business on your laptop.** The same day, delete the copy and type
`dropdb rentalos_restored`.

## The nightly copy failed

People work on and notice nothing, and the host still has its own last 3 days. But every
night without a copy is one that cannot be brought back later. Mend it the same day.

1. `rentalos-backup`, Runs, the log of the last run. Its last lines say why:

   | It says | It means |
   |---|---|
   | `Set ...`, and `No copy was made.` | That value is empty on the page Environment |
   | `password authentication failed`, or no connection to a server | One of the five values of `PG...`. After a restore or a new password they change here too: [Point the app at another database](#point-the-app-at-another-database), step 2 |
   | `recipient` | `BACKUP_RECIPIENT` is not the public key, which begins with `age1` |
   | `Forbidden`, or another word of `rclone` | The bucket: its name, its address, or a token that ended. Or that company is down today |

2. Put the value right on the page Environment, then Save and deploy.
3. Trigger Run. It worked when the log says `Kept rentalos-...` and the file is in the bucket.
4. It says the same again, and every value is right: look at the pages of the host and of the
   bucket's company, and press Trigger Run again later that day.

`rentalos-cleanup` can fail too. Its log says why, and nothing is lost: it only takes ended
sessions away.

## The system is down

**The client, at once:** go on with the notebook. Write down, with the time:

- each load that leaves: the booking's number, and what was really loaded;
- each load that comes back: how many of each item, how many broken;
- each new promise: the customer with their phone number, the date, the items. Say "I will
  confirm" for a busy date, because nobody can see what is free;
- each payment: from whom, how much, how it was paid.

**Who tells whom:** the monitor or the client tells the developer. The developer answers at
once with one message: I have seen it, use the notebook, next word at this time. And one
more when it works again. The client tells the staff.

**The developer:** open `/health/` on the site's own name.

| It answers | It means | Do |
|---|---|---|
| `{"status": "ok"}` | The site works | One person's internet, or [sign-in](#people-and-sign-in). Or one page is broken: look at Sentry |
| `unavailable` (503) | The database does not answer | Step 2 below |
| The host's maintenance page | Maintenance Mode is on | Turn it off, if you are done |
| Nothing, 502, or an error page of the host | The site does not run, or the database does not answer: the host soon sends nobody to a site whose `/health/` fails, and restarts it ([its page](https://render.com/docs/health-checks)) | The four steps below |
| No such name, or a warning about safety | The domain ran out, or its DNS changed | The seller of the domain |

1. [The host's own state](https://status.render.com). Is it down for everybody: wait, and
   tell the client. Is there an unpaid bill: the client pays.
2. **The database, before any restart or way back,** because neither one mends it. Open
   `rentalos-db`: does it say Available? It is suspended because its disk is full: Info,
   Resume Database, then add storage on Plan. In the Logs of `rentalos` the line is
   `Health check: the database did not answer.`
3. Was there a release today: [go back](#back-to-the-version-before).
4. Otherwise `rentalos`, Logs, and then Deploys, Manual Deploy, Restart service.

### Afterwards: type the day in

The order matters, because each step decides which pieces are free for the next.

1. **What left.** Mark Out, with what was really loaded. A booking that was new, or changed
   before it left: type that first, then its Mark Out. The page says that a new one is short:
   type it as in the last lines of this part, and count it when it is back.
2. **What came back.** The return check, from the paper.
3. **New bookings and changes.** Now they are checked against what is really there. One that
   is short was promised too often: call the customer today.
4. **Payments, and money that was given back,** each with its real day. Money that was kept or
   moved gets the day it is typed. What is given back, kept or moved is chosen in Accounts.
5. Read the Godown page and Home against the notebook, line by line.

An Out and a count carry the time they are typed. **An event that is over** cannot be typed
with its real day any more. Its bill and its payments still need a booking:

- Make it with today as its day. Its pieces are promised for today, so the page says that it
  is short: take the next day on which they are free.
- Write the real day beside the name of the event, like "Wedding on 14 December", because the
  final bill prints that name.
- Then mark it Out and count it back at once, so its pieces are free again.

## People and sign-in

**An Owner gets no code by email.** In this order:

1. They look in spam, and read what the page says: after too many tries it says when to ask
   again.
2. Make a code by phone, in the shell of `rentalos` (SIGN-14):
   `uv run python manage.py sign_in_code anjali@example.com`. **Call them on the number you
   know, and read it to them. Never give one to somebody who called you:** it lets them in
   as the Owner. It lasts 10 minutes, and goes into the same box on the sign-in page.
3. "No Owner who is turned on has this email": another spelling, or another Owner turned
   them off.
4. Then find out why: the page of the mail sender shows each email and what became of it.

**A lost phone.** The Owner opens Users, the person, Turn off: every device is signed out at
once. Then Turn on, and a new code for the new phone. It is the Owner's own phone: another
Owner does the same. There is no other Owner: in the shell, with their email in it:

```
uv run python manage.py shell --verbosity 0 --command "from apps.users.selectors import owner_by_email; o = owner_by_email('anjali@example.com'); o.set_unusable_password(); o.save(update_fields=['password']); print('Signed out everywhere')"
```

Then a code by phone. They change the password of their mailbox too: it was open on that
phone.

**A person leaves.** The Owner turns them off the same day. Their past work stays, with
their name. They were an Owner: another Owner does it, because nobody turns themselves off.
They knew a password of the list below: change it.

**An Owner's email changes.** That is not built (SIGN-40): add them once more as a new Owner
with the new email. They sign in there, and turn the old one off.

**The admin's page, for an emergency.** It shows the users and no business record, and it
is off, so nobody can try a password there (SIGN-35). It is the last way, when the Users
screen and the lines above do not help:

1. You need an account of your own, made once, in the shell of `rentalos`:
   `uv run python manage.py createsuperuser`. Leave the email empty, and take the password from
   your password manager.
2. `rentalos`, Environment: `DJANGO_ADMIN` with the value `on`. Save and deploy. Sign in at
   `/admin/` on the site's own name.
3. **Take the setting away again,** the same day. Save and deploy. Your account may stay: with
   no such page its password opens nothing.

## A secret got out

Also when it was only for a minute in a chat, a picture or a commit: in the public repo it
is out for good, so taking the commit away does not help. Make a new one, put it in its
place, then end the old one. After a change at Environment: Save and deploy. A nightly job
takes a new value only with a deploy too.

| What | New one | What people notice |
|---|---|---|
| The way into Render, GitHub, Cloudflare or the domain | A new password at once, end the other sessions, look for API and SSH keys you do not know. **Whoever was inside Render saw every value there: change all of this list** | Nothing |
| `DJANGO_SECRET_KEY` | [Below](#a-new-secret-key) | Everyone signs in again |
| The Owner's mailbox | It opens the business. [Sign the Owner out everywhere](#people-and-sign-in), then a new password and second step there. The code by phone lets them in meanwhile | The Owner signs in again |
| `SMTP_PASSWORD` | A new key at the mail sender, for each server its own. Then delete the old one | Nothing |
| `DB_PASSWORD` | It opens nothing alone, because the database is closed to the internet. By day, and on staging first: `rentalos-db`, Info, [New default credential](https://render.com/docs/postgresql-credentials). Type the new user and password at the three services, as in [Point the app at another database](#point-the-app-at-another-database), then delete the old one | Nothing |
| The token of the bucket | A new token, both parts at `rentalos-backup`, Trigger Run, see the copy, then delete the old token. The lock keeps the copies of 30 days | Nothing |
| The private key of the copies (`rentalos-key.txt`) | A new pair, the public one into `BACKUP_RECIPIENT`, Trigger Run. A new token too: with both, somebody reads the old copies. Keep the old key for 90 days, as long as its copies are there | Nothing |
| The deploy hook | `rentalos`, Settings, Regenerate hook, then the secret at GitHub. It can only deploy a commit of this repo | Nothing |
| `SENTRY_DSN` | A new key in the project's settings. It can only send made-up errors | Nothing |

**The private key of the copies is lost, not stolen:** make a new pair today. No old copy can
ever be opened again, so press Trigger Run, and bring that copy back.

### A new secret key

Make one: `uv run python -c "import secrets; print(secrets.token_urlsafe(64))"`

- **The old one got out:** put the new one into `DJANGO_SECRET_KEY`, and nothing else.
  Everyone is signed out, and that is what you want. Tell the Owner first: they sign in by
  email, and then make a code for each person.
- **It changes for another reason:** put the old one into `DJANGO_SECRET_KEY_FALLBACKS`
  first, then the new one into `DJANGO_SECRET_KEY`, and save both together. Nobody notices.
  **Take the old one away 30 days later.** Who was not here meanwhile needs a new code.

A sign-in code that was made just before does not work any more, either way.

## Each month

Half an hour, on a quiet day. Write down what you saw.

1. **Bring the newest copy back** [on your own machine](#on-your-own-machine). The date in
   its name says that the job still runs.
2. **The cost:** the bill of the host, and how full the database's disk and the bucket are.
   How many emails went out.
3. **Sentry and the monitor:** anything that came more than once.
4. **The memory of `rentalos`,** on its page Metrics, over all the days since it last
   started: it goes up and down, and stays under about 400 MB of the 512. When it only
   climbs, something keeps memory. Deploys, Manual Deploy, Restart service on a quiet evening
   helps for a while. Open an issue: a bigger plan only puts it off.
5. **Are pages slow?** Take a bigger plan for the database first, not for the site.
6. **The Owner looks at Users:** is everybody there still working here?
7. **A fallback key** older than 30 days goes away. [`DJANGO_ADMIN`](#people-and-sign-in) is not on.
8. **The updates,** as a normal pull request. Each takes an exact version that has been out
   for at least a week:
   - the packages, uv, Node and the Python in `.python-version`;
   - the digests of uv and rclone in the two Dockerfiles, with their versions;
   - the files kept from outside: the font, the icons, htmx.

   Read the release notes of Django, PostgreSQL and psycopg too, because `uv audit` can miss
   a security fix. A security fix does not wait for the month.
