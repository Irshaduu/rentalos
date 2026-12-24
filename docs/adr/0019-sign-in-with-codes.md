# 0019: Sign-in: a code by email for the Owner, a code from the Owner for everyone else

**Status:** Proposed (2026-11-29). Built 2026-12-23. Accepted when it is
checked on the client's iPhone on staging: the last point below.

## Context

- Step 1 builds sign-in and roles (`docs/ARCHITECTURE.md`, open decision
  2). The rules: `docs/rules/sign-in.md` and `docs/rules/roles.md`.
- Four roles sign in: Owner, Accountant, Office Staff and Godown Manager
  (ROLE-1). Every person has their own login; nobody shares one, so the
  history can say who did each thing.
- The devices (`docs/DESIGN.md`): the Owner on a phone; the Accountant on
  their own laptop, mostly from home, or a phone; the office on its own
  laptop; the field marketing team and the Godown Manager on phones or a
  tablet, the godown with a weak mobile signal. No laptop is shared between
  roles.
- The Owner works in the business all day, so letting a new device in is a
  small task for them (the developer's word, 2026-11-29).
- People stay signed in for weeks, so they rarely type a password, and they
  forget it. Then they need the Owner anyway. A password the Owner sets is
  known to the Owner, and a password shared with a colleague stays known
  after that colleague leaves.
- Six ways were compared:
  - **a phone number and a password:** no outside service, but weak and
    forgotten passwords, and the Owner is still needed for every forgotten
    one;
  - **a code by email for everyone:** every person would need their own
    mailbox, read every day, and the staff rarely use email;
  - **a code by SMS or WhatsApp:** every message costs money; SMS needs DLT
    registration, and WhatsApp needs Meta's approval;
  - **linked devices,** as the developer's earlier project plans: a new
    device shows a code, and the Owner types it in and picks a login. A
    leaked code is useless to anyone else. But it needs a page that waits
    and keeps asking the server, a list of logins to pick from, and the
    sign-in handed over to the waiting browser. It is not yet built or
    proved on a real iPhone;
  - **a code from the Owner:** the Owner makes a code for one person and
    sends it to them; the person types it on their own device. On that
    device, it is a plain sign-in form;
  - **Face ID or a fingerprint (passkeys):** no password and no code, but a
    passkey belongs to one web address, which step 2 chooses, and it needs
    a new library and a test on the client's iPhone.
- The developer's earlier project built and tested an Owner's email code on
  Django 6.1 and PostgreSQL 18: 6 digits, 10 minutes, a hash keyed with the
  server's secret key, and limits counted in the database. It is adapted
  here, and its tests run again on this system.
- A code typed alone, with no email or name beside it, must be long enough
  that guessing is hopeless. The OAuth device flow (RFC 8628) gives 8
  letters from 20 as its example, about 34.5 bits.
- Each machine already sets its own mailer (`MAILERS`): this laptop prints
  mail in the terminal, and the tests keep it in memory. A real mail
  service comes in step 2.
- The developer runs two systems that need the same thing. One design in
  both means one set of rules and tests to keep right, and fixes that move
  both ways.

## Decision

- **No passwords, usernames or phone numbers for the people of a
  business.**
- **An Owner signs in with their own email and a 6-digit code sent to it**
  (SIGN-4 to SIGN-14), adapted from the earlier project.
- **Everyone else signs in with a code from an Owner** (SIGN-15 to
  SIGN-22). The Owner makes it on the person's row of the Users screen and
  sends it to them, for example by WhatsApp. It is 8 letters from 20, lasts
  10 minutes, works once, and is never made for an Owner. Making a code is
  a permission (ROLE-41, ADR-0020), so it can later go to the Accountant
  with one line.
- **One model for every kind of code:** `SignInCode` in `users`, with the
  person it is for, the hash, when it was made, when it ends, its wrong
  tries, when it was used, and who made it. The hash is keyed with the
  server's secret key (Django's `salted_hmac`) and compared in constant
  time. Using a code locks its row, so two devices with one code never both
  get in (SIGN-22).
- **One authentication backend, in place of Django's `ModelBackend`,** and
  the only one in `AUTHENTICATION_BACKENDS`, so every way in goes through
  it: an Owner's email code, a code of 8 letters, and the developer's
  password at the Django admin's page, with the lockout (SIGN-34, SIGN-35).
  A person of a business has no usable password.
- **Staying signed in:** Django's database sessions, until 30 days after
  the last visit (`SESSION_COOKIE_AGE`, with `SESSION_SAVE_EVERY_REQUEST`),
  not ended when the browser closes (SIGN-25). The session of somebody who has
  not signed in lasts a day (SIGN-41): anyone can start one, with no account.
  Both are in one small class of ours (`apps/users/sessions.py`), so no page has
  to remember it.
- **Sign out asks first,** because a new code is then needed (SIGN-30).
- **Turning a person off** ends every session of theirs at the next
  request, and no code works for them (SIGN-33). Django checks each session
  against a hash of the user's password field. Turning off gives that field a
  new unusable value, so even a device that was not used meanwhile stays
  signed out when the person is turned on again (SIGN-38).
- **A bad day for email:** a command for the developer makes a code of 8
  letters for an Owner, to give by phone (SIGN-14). It works on any device and
  needs nothing from the emails. The earlier project gives a new value to the
  code by email that a browser waits for. That fails on the very day it is
  for: when the email cannot go out, there is no such code (SIGN-12).
- **The mail service** for the Owner's codes is set up in step 2, with the
  domain's SPF, DKIM and DMARC records, so codes land in the inbox.
- **One design for both systems:** once this one is built and tested, the
  developer's earlier project checks it in its own work, against its own
  linked devices ADR. Nothing there changes from here.
- **Not built now:** a list of signed-in devices with Remove; changing an
  Owner's email; passkeys, later, with their own ADR, once the web address is
  fixed.
- **A limit for each internet address** (SIGN-21, built 2026-12-24,
  `apps/users/addresses.py`), beside the limit of each browser. The host's proxy
  says the address in a header, and a visitor can write most headers too, so the
  limit is off until one setting, `CLIENT_IP_HEADER`, names a header that is
  proved on staging (`docs/RUNBOOK.md`). The count stays in the app's
  memory: no address of a person is saved, and one process serves the app
  (ADR-0026).

## Consequences

- Nobody has anything to remember, and no password can be guessed, reused
  or shared.
- **One answer for any email (SIGN-4) hides less than it seems.** The email
  goes out while the page waits, so an Owner's address answers a little
  slower than a stranger's, and only an Owner's can answer that the email did
  not go out (SIGN-12). Somebody who looks for it could learn that an address
  is an Owner's. Accepted: it opens nothing without the code, and the limit
  per internet address slows the asking.
- **A stranger who knows an Owner's email can keep codes by email from that
  Owner,** with 3 asks an hour: each ask ends the Owner's own code (SIGN-8) and
  spends their limit (SIGN-9), and the page still says a code is on its way.
  With 10 asks they keep them for a whole day.
  An Owner who is signed in already notices nothing but the emails. A limit
  per internet address does not stop so few asks. Accepted: it lets nobody in,
  and the code by phone (SIGN-14) gives the Owner a way in that such asks
  cannot touch.
- **The same stranger can guess.** They get 10 codes a day with 5 tries each
  (SIGN-9, SIGN-11): 50 tries at a code of 1,000,000, so about 1.8 percent in a
  year of trying every day. With only the 3 an hour of the first plan it was 360
  tries a day, and 12 percent. Accepted: the Owner gets an email for every code,
  10 a day that they never asked for, and tells the developer. A code of 8 digits
  would make it 100 times less, if it is ever needed.
- A code by phone lets in whoever types it, as the Owner. So the developer
  calls the Owner on a number they know, and never gives one to a caller.
- Every new device of a staff member needs an Owner, or later a person
  given the permission. So does a device that was not used for 30 days.
- An Owner's email is the key to the business. It must be their own
  mailbox, never one that others read, with its own 2-step verification
  turned on.
- A code from an Owner travels in a message, and whoever types it first
  gets in. Kept small: it lasts 10 minutes and works once, and a leak
  shows at once, because the real person's code then stops working.
- A caller can pretend to be a member of staff and ask for a code, as with
  any way that lets an Owner approve a device. The Owner must be sure who
  is asking.
- Each signed-in request writes its session once more, to move its end
  date: the price of 30 days from the last visit.
- Ended sessions stay in the database until a clean-up takes them out, each
  night: Django's own `clearsessions` (`render.yaml`). Used and ended codes stay
  for good. There are few, none holds the code itself, and they say who let whom
  in (SIGN-9 counts them, SIGN-19 reads them).
- In the earlier project, a new secret key with no fallback signed every
  device out (measured there). Here that means a new code for everyone. So
  `docs/RUNBOOK.md` says: change the secret key only with the old one in
  `DJANGO_SECRET_KEY_FALLBACKS`, unless the old one got out; on a server move, keep the address, the key and
  the sessions; after a restore, check who is turned off, and end the sessions when a
  phone was lost since.
- `SignInCode` belongs to a user, not to a business, so it joins the user
  on the list of models that do not build on `BusinessModel`
  (`tests/test_business_records.py`).
- Before go-live, on the client's iPhone on staging: an Owner signs in with
  an email code, a member of staff with a code from the Owner, and both are
  still signed in after a week.
