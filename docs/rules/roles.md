# Rules: roles

The rules of Users and roles (`docs/MODULES.md`): who may do what. Built in
step 1 (`docs/PLAN.md`), with the roles ADR, which is built from this file.
Which screens each role opens: `docs/SCREENS.md`. Words:
`docs/GLOSSARY.md`.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.
- Step 1 checks these rules again before it builds them, and each part's
  loop checks its own rows in "Who may do what".

## The roles

- **ROLE-1** Four roles sign in: Owner, Accountant, Office Staff and
  Godown Manager. They are fixed in the code: a business never makes its
  own roles, and never changes what a role may do. A change comes in a
  release.
- **ROLE-2** A role belongs to a person's place in the business, their
  membership, never to the user. So a second business or branch can later
  give the same person another role.
- **ROLE-3** Users are not staff. The site manager does not sign in in
  Release 1, and works from the printed Loading Sheet.
- **ROLE-4** The Owner may do everything. In the code, each permission
  still names the Owner, one by one, like every other role (ROLE-5).
- **ROLE-5** A new role starts with no permission at all, and is given
  each one by name.

## How a page is guarded

- **ROLE-6** A page, a menu item, a form or a template asks for a
  permission, like "change a rent", never for a role. A test fails when
  any of them, or a selector that reads for them, checks a role by its name.
- **ROLE-7** Who has which permission is written once, in the code. A
  permission moves to another role with one line, and no page changes.
- **ROLE-8** A menu item, a button or a link shows only to the roles its
  page lets in. A door a role can see but not open is worse than no door.
- **ROLE-9** A box a role may not change is left out of its form, so the
  server never takes that value from that role, even if it is sent.
- **ROLE-10** A signed-in person whose role may not open a page gets "Not
  open to your role", with none of the page's data (`docs/DESIGN.md`,
  Screen states).
- **ROLE-11** Every page is tested for every role, with the answers typed
  by hand, never read from the list of permissions.

## Who may do what

The Owner may do all of it (ROLE-4). Each row is the default, to confirm
with the client (`docs/MODULES.md`, point 16). An empty cell means no.

### Stock (step 3)

| ID | Action | Accountant | Office Staff | Godown Manager |
|---|---|---|---|---|
| ROLE-12 | See the purchase price (point 2) | Yes | | |
| ROLE-13 | Add an item, with its first rent and its first count | | Yes | Yes |
| ROLE-14 | Change an item's name, category or photo | | Yes | Yes |
| ROLE-15 | Change a saved rent. Saved estimates and bookings keep the rent they were made with | Yes | | |
| ROLE-16 | Set or change the purchase price | Yes | | |
| ROLE-17 | Change the count of a saved item, with why | | | Yes |
| ROLE-43 | Open Availability | | Yes | Yes |

- An item's box opens to every role, and shows how many of its pieces are
  available on a day, and who has them. ROLE-43 is only for the page that shows
  every item at once.
- Only the two who give discounts change a saved rent (ROLE-15), so
  nobody else can give a hidden discount by lowering a rent before an
  estimate.
- If Office Staff need to change saved rents while they type the first
  stock list, they are given ROLE-15 for those weeks only, and the client
  is asked.

### Estimates and bookings (step 4)

| ID | Action | Accountant | Office Staff | Godown Manager |
|---|---|---|---|---|
| ROLE-18 | See the money of an estimate or a booking: its rent, charges, payments and balance | Yes | Yes | |
| ROLE-19 | Add or change a customer | | Yes | |
| ROLE-20 | Make or change an estimate, and set its follow-ups | | Yes | |
| ROLE-21 | Make an estimate a booking | | Yes | |
| ROLE-22 | Change a booking | | Yes | |
| ROLE-23 | Cancel an estimate or a booking, with a reason | | Yes | |
| ROLE-24 | Add a borrowed item line (step 7) | | Yes | |
| ROLE-25 | Print or share an estimate | | Yes | |
| ROLE-44 | See the bookings list and the customers | Yes | Yes | |
| ROLE-45 | Give a new expected back time to a load that is Out | | Yes | Yes |
| ROLE-46 | Add or change a venue's map link | | Yes | Yes |

- For a role with no money (ROLE-18), the answer of a page has no amount and no
  word about one: not that a bill is still to make, nor whether it is paid. The
  steps of a booking end at Back, and one that is Back is only Back. A cancelled
  one says who cancelled it and when, but not why: the reason, or the note, can
  be about the price. Only the status Billed stays, with no amount: from then on
  the count cannot change (GODOWN-17).

### Godown (step 5)

| ID | Action | Accountant | Office Staff | Godown Manager |
|---|---|---|---|---|
| ROLE-26 | Print the Loading Sheet and the delivery list (point 22) | | | Yes |
| ROLE-27 | Mark Out, with what was really loaded; and undo it | | | Yes |
| ROLE-28 | Do the return check, and save the count | | | Yes |
| ROLE-29 | Mark missing pieces as come back, whole or broken, once they are in the godown, and undo it; mark a charged piece as Found, and undo it (GODOWN-21) | | | Yes |
| ROLE-30 | Mark a borrowed item given back to its owner (step 7) | | | Yes |
| ROLE-31 | Print or share the Missing & Damage bill | Yes | Yes | |

### Accounts (step 6)

| ID | Action | Accountant | Office Staff | Godown Manager |
|---|---|---|---|---|
| ROLE-32 | Add the extra charges | Yes | | |
| ROLE-33 | Give a discount, and choose the round-off | Yes | | |
| ROLE-34 | Make the final bill | Yes | | |
| ROLE-35 | Print or share the final bill | Yes | | |
| ROLE-36 | Record a payment (point 18) | Yes | | |
| ROLE-37 | Correct a payment, kept with who, when and what it was | Yes | | |
| ROLE-42 | Cancel a final bill, with a reason, so it can be made again | Yes | | |
| ROLE-40 | Choose what happens to money to give back: paid on a cancelled booking (point 20) or on an estimate whose date has passed, or paid above the final bill | Yes | | |
| ROLE-49 | Open Accounts and All payments, and save a month of payments as a file | Yes | | |
| ROLE-48 | Type what one borrowed piece costs when it is missing or broken (GODOWN-23) | Yes | | |

### Owner only

| ID | Action | Step |
|---|---|---|
| ROLE-38 | Add a user with a role, change their name or role (SIGN-40), or turn one off or on | 1 |
| ROLE-39 | See the Overview (point 7) | 8 |
| ROLE-41 | Make a sign-in code for a person, never for an Owner (`docs/rules/sign-in.md`) | 1 |
| ROLE-47 | Change the business's details, printed on the papers | 1 |

- ROLE-41 can later go to the Accountant too, with one line (ROLE-7), if
  the Owner wants it.
- Every role opens Home, a booking's page and Stock. What each sees on them
  follows the rows above.
