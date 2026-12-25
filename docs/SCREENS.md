# Screens

Every screen of Release 1: who opens it, and how the screens link. Each
role's menu comes from this list. Who may do what on a screen:
`docs/rules/roles.md`. How screens look: `docs/DESIGN.md`. Words:
`docs/GLOSSARY.md`.

- A screen comes with its part, in the step named beside it
  (`docs/PLAN.md`). A screen that is not built yet has no menu item and no
  link.
- A box opens over the screen it comes from, so the person never loses
  their place.
- Each part's loop checks its own screens again before it builds them
  (`CONTRIBUTING.md`).

---

## Each role's menu

| Role | Menu, in this order |
|---|---|
| Owner | Home, Availability, Bookings, Accounts, Godown, Stock, Overview |
| Office Staff | Home, Availability, Bookings, Stock |
| Godown Manager | Home, Godown, Availability, Stock |
| Accountant | Home, Accounts, Bookings, Stock |

- The top of the menu shows the signed-in role and the person's name,
  beside the first letter of the name in a circle. A tap on it opens Sign
  out, and for the Owner also Users and Business details.
- The Accountant has Stock to change rents and purchase prices
  (`docs/rules/roles.md`).
- A laptop's sidebar shows every section, in this order.
- A phone shows at most five tabs. A role with more than five sections
  gets its first four as tabs, and More as the fifth, a short list of the
  rest. Today that is only the Owner, whose More holds Godown, Stock and
  Overview. A page under More lights the More tab.
- The Owner has Accounts before Godown, because Godown's daily steps
  already reach the Owner on Home, in the event details box, while money
  has no other way in on a phone: Home shows no money.
- A new section joins the end of its role's list, so on a phone it lands
  in More once a role has more than five.
- Customers are reached from Bookings and from a booking, not from the
  menu. Their pages light the row of Bookings.
- A final bill is a page of its booking, so it lights Bookings too, also when it was
  opened from Accounts.
- The Godown Manager comes to a booking from an item, from Home and from the
  Godown, and has no list of them. So a booking lights their row of Godown.
- Signing in opens Home, the start page of every role.

## Every screen

| Screen | Who opens it | What it is for | Step |
|---|---|---|---|
| Sign in | anyone signed out | Start using the system: an Owner with their email and the code sent to it, everyone else with a code from an Owner; an Owner whom no email reaches, with a code by phone (`docs/rules/sign-in.md`) | 1 |
| Users | Owner | Add a user with a role, change their name or role, turn one off or on, and make a sign-in code for a person | 1 |
| Business details | Owner | What every paper prints at its top and foot | 1 |
| Stock | every role | One card per category, with search | 3 |
| Item box | every role | The photo, the rent, where the pieces are, who has them, the next three weeks, every count change, and every price change | 3 |
| Add an item | Owner, Office Staff, Godown Manager | Photo first, big category buttons, similar names shown, Save and add another | 3 |
| Edit an item | every role | Each role sees only the boxes it may change | 3 |
| Change the count | Owner, Godown Manager | Pieces in or out, with why | 3 |
| Home | every role | The month calendar, then every booked event from today on, nearest first. No money | 4 |
| Day box | every role | One day of the calendar: its events, or its loads for the Godown Manager | 4 |
| Event details box | every role | The event card opened up, with no money: a problem first, the venue with Map and Share, the trip with its times, the hand-overs, the load, and Open the booking. The Owner and the Godown Manager get their next step at its stop, on the day it is due, and the delivery list once a load left | 4 |
| Availability | Owner, Office Staff, Godown Manager | What is available on a day, by category, with search | 4 |
| Bookings | Owner, Office Staff, Accountant | The follow-ups due, then estimates and bookings by event date, with search and filters | 4 |
| New estimate | Owner, Office Staff | The customer, the event details and the items, with what is available over the booking's trip. A customer or a venue that is not there yet is added in its place on the form. Also opened from a customer, from a day on Availability, and by Copy on an earlier one | 4 |
| Estimate or booking | every role | Its journey as steps, with the one next step for this role; its pieces; its event details; its money, except for the Godown Manager | 4 |
| Edit an estimate or a booking | Owner, Office Staff | The same boxes as New estimate. Once it is Out, only those that can still change, and more pieces for a second trip (BOOK-15) | 4, 5 |
| Estimate paper | Owner, Office Staff | The estimate, to print or share | 4 |
| Customers | Owner, Office Staff, Accountant | Every customer, with search, and what each still owes | 4 |
| Customer | Owner, Office Staff, Accountant | One customer's details, bookings and what they owe, and the way to put them together with another (CUST-8) | 4 |
| Customer box | Owner, Office Staff | Add or change a customer | 4 |
| Put together box | Owner, Office Staff | A customer typed twice: pick the right one, from those with nearly the same name or by typing (CUST-8) | 4 |
| Map link box | Owner, Office Staff, Godown Manager | The Google Maps link of a venue, once, and a new one when it was wrong. Opened from a booking, or from the event details box, which comes back after it | 4 |
| Follow-up box | Owner, Office Staff | What the customer said, and when to call again | 4 |
| Cancel box | Owner, Office Staff | Cancel an estimate or a booking, with why | 4 |
| Godown | Owner, Godown Manager | The timetable: what is late, then each day's loads by the clock, the missing and broken pieces, and the borrowed items to give back | 5 |
| Loading Sheet | Owner, Godown Manager | The printed sheet for one booking, or for a second trip's items, and a word when it changed after its last print | 5 |
| Delivery list | Owner, Godown Manager | The items sent, to print or share for the customer (`docs/MODULES.md`, point 4) | 5 |
| Mark Out box | Owner, Godown Manager | Out in one step, or with what was really loaded. Opened from a booking, or from the event details box, which comes back after it | 5 |
| New time back box | Owner, Office Staff, Godown Manager | A new expected back time for a load that is Out | 5 |
| Undo Out box | Owner, Godown Manager | Asks before a wrong Mark Out is undone | 5 |
| Return check | Owner, Godown Manager | The count, in the Loading Sheet's order | 5 |
| Came back box | Owner, Godown Manager | Missing pieces that came back, whole or broken; and undo it | 5 |
| Found box | Owner, Godown Manager | Charged pieces that came back after the final bill; and undo it | 6 |
| Given back box | Owner, Godown Manager | How many borrowed pieces went back to their owner | 5 |
| Price of a borrowed piece box | Owner, Accountant | What one costs when it is missing or broken | 5 |
| Missing & Damage bill | Owner, Office Staff, Accountant | The missing and broken pieces with their charges, to print or share | 5 |
| Accounts | Owner, Accountant | Money to give back, keep or move, final bills to make, balances due, and the payments of the last 7 days | 6 |
| All payments | Owner, Accountant | The payments of one month, with how much came each way, and the month as a file for a spreadsheet | 6 |
| Final bill | Owner, Accountant | The extra charges, from the booking on; the discount and the round-off once it is Back. Once made: its balance, its payments, and the bill to print or share | 6 |
| Make the bill box | Owner, Accountant | Asks before a final bill is made, with everything it adds up to | 6 |
| Cancelled bill | Owner, Accountant | A final bill that was cancelled, with why, and its paper | 6 |
| Add payment box | Owner, Accountant | Money received: the amount, the date and how it was paid, with one line for each way when it is mixed (`docs/MODULES.md`, point 19) | 6 |
| Correct a payment box | Owner, Accountant | Mark a wrong payment, with why, and type the right one | 6 |
| Correct it box | Owner, Accountant | Mark money that was given back, kept or moved as wrong, with why. It waits again | 6 |
| Cancel the bill box | Owner, Accountant | Cancel a final bill, with why, so it can be made again | 6 |
| Money to give back box | Owner, Accountant | Money paid on a cancelled booking: give it back, keep it, or move it to another booking (`docs/MODULES.md`, point 20). Money paid on an estimate whose date has passed, or above a final bill: give it back or move it | 6 |
| Overview | Owner | What needs the Owner, one month in money, the items that earn most in it, and the last 6 months (`docs/MODULES.md`, point 7) | 8 |

- Every screen also has the shared state pages: not found, not open to
  your role, a form open too long, a request that cannot be read, a send that
  is too big, server error, session expired, and offline (`docs/DESIGN.md`).
- Borrowed items have no screen of their own (step 7). They are lines on
  the estimate and the booking, and show on the Loading Sheet, the return
  check and the bills. Those that their owner still waits for stand on Godown
  and in a card of their booking (BORROW-4).
- There is no search across everything: Stock, Bookings and Customers each
  have their own, in the same shape. What needs the Owner stands on the
  Overview, never on Home.

## How the screens link

Square: a screen. Round: a box over the screen it comes from.

```mermaid
flowchart LR
    signin["Sign in"] --> home

    subgraph menu ["The menu"]
        home["Home"]
        avail["Availability"]
        bookings["Bookings"]
        godown["Godown"]
        accounts["Accounts"]
        stock["Stock"]
        overview["Overview"]
    end

    top("Top of the menu") --> users["Users"]
    top --> details["Business details"]
    top --> signout("Sign out")

    home --> daybox("Day box")
    daybox --> booking
    home --> evbox("Event details box")
    evbox --> booking
    evbox --> maplink
    daybox --> avail
    evbox --> sheet
    evbox --> markout
    evbox --> returncheck
    evbox --> delivery

    stock --> itembox("Item box")
    avail --> itembox
    stock --> additem["Add an item"]
    itembox --> edititem["Edit an item"]
    itembox --> count("Change the count")

    avail --> newest
    bookings --> newest["New estimate"]
    bookings --> booking["Estimate or booking"]
    bookings --> customers["Customers"]
    customers --> customer["Customer"]
    customer --> together("Put together box")
    customer --> booking
    newest --> booking
    booking --> customer
    booking --> editbooking["Edit an estimate or a booking"]
    booking --> estpaper["Estimate paper"]
    booking --> mdbill["Missing & Damage bill"]
    booking --> bill
    booking --> followup("Follow-up box")
    booking --> cancel("Cancel box")
    booking --> maplink("Map link box")

    booking --> sheet["Loading Sheet"]
    booking --> delivery["Delivery list"]
    booking --> markout("Mark Out box")
    sheet --> markout
    booking --> returncheck["Return check"]
    godown --> booking
    returncheck --> booking

    accounts --> payments["All payments"]
    accounts --> bill["Final bill"]
    accounts --> booking
    bill --> pay("Add payment box")
    bill --> make("Make the bill box")
    bill --> cancelbill("Cancel the bill box")
    bill --> cancelled["Cancelled bill"]
    booking --> found("Found box")
    booking --> pay
    booking --> giveback("Money to give back box")
    accounts --> giveback
    bill --> giveback
    payments --> booking
    booking --> correctpay("Correct a payment box")
    booking --> correctit("Correct it box")
    overview --> booking
    overview --> bill
    overview --> itembox
    overview --> details
```
