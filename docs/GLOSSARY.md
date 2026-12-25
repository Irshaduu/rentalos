# Glossary

One name for each thing. The word a person reads on screen is the word in
the code (models, functions, files, addresses) and in the docs.

- A new word goes here before it is used anywhere. Each part adds its words
  in step 1 of the loop (`CONTRIBUTING.md`), and fills its "In code" names
  then.
- The client's own words are used wherever they are clear; a cleaner word
  only where his is unclear.
- No software words on screen: never inventory, SKU, invoice, tenant or CRM.
- "Never say" holds the words we do not use, on screen or in code.

## The business

| Say | In code | Never say | Means |
|---|---|---|---|
| Business details | `BusinessDetails` | letterhead, profile | What every paper prints about the business: its name, address, phone numbers, logo, how to pay, and a line for the foot |
| Business | `Business` | tenant, company (for the business) | The rental business that uses the system, with all its branches |
| Branch | `Branch` | | A separate unit of the business, with its own godowns and possibly its own partners. One today |
| Godown | `Godown` | warehouse, store | A storage place. One today |
| Section | | sector | One part of the business: Godown, Sales or Accounts. The work of one or more roles, not a record |
| Accounts | `bills` (its app) | | The section of final bills and payments, the Accountant's work. Its app is `bills`, so the word never meets the `users` app |

## Stock

| Say | In code | Never say | Means |
|---|---|---|---|
| Item | `Item` | product, SKU | One type of thing the business rents out |
| Category | `Category` | | A group of items: Counters, Serving Vessels, Cloths, Premium (showpieces and premium vessels). Its sign is the icon that stands for an item with no photo |
| Photo | `ItemPhoto` | image, picture (on screen) | An item's one photo: a small square in the lists, big in the item's box |
| Piece | | unit | One single thing of an item. Every count is in pieces |
| Stock | | inventory, quantity on hand | How many pieces of an item the business owns |
| Count change | `CountChange` | adjustment, movement | One change to the pieces an item has: how many in or out, why (picked from a list), who and when. The pieces owned are the sum of these changes |
| Available | | free stock | Pieces of an item that are free over a stretch of time: not held by a booking, not out, not missing (ADR-0013) |
| Availability | | | How many pieces of each item are available at each moment. A day shows its lowest count. Always right: the client's first rule |
| Price change | `PriceChange` | | One change of an item's rent or purchase price: what it was, what it is, who and when |
| Name change | `NameChange` | | One new name of an item: what it was, what it is, who and when. On screen the list of them is Old names |
| Why | `Why` | cause, type | The reason of a count change, picked from a list. Each one goes one way: in or out |
| In the godown now | `in_godown` | on hand | The pieces that are really there: the pieces owned, less those out and those missing or broken. Only these can be taken out of the stock |
| Standing | `Standing` | | How an item's pieces stand at one moment: owned, booked, out, missing or broken, and what is left. Worked out, never saved. Not shown on screen |
| Hold | `Hold` | reservation, block | Pieces of one item that nobody else can have over a stretch of time. Worked out from a booking or a missing piece, never saved (ADR-0021). Not shown on screen |
| Short | | overbooked | Fewer pieces than bookings need, and by how many: 2 short. Always in red |
| Few left, None left | | low stock | Under a fifth of the pieces owned are available; or 0 are |
| Purchase price | `purchase_price` | cost price | What one piece cost the business. Also what the customer pays for a broken or missing piece |
| Rent | `rent` | rate, price (alone) | What the business charges for one piece per booking. The same for every event and every customer |

## Sales

| Say | In code | Never say | Means |
|---|---|---|---|
| Customer | `Customer` | client, party (alone) | Whoever books: an event company or a direct party |
| Event company | | | A customer that is another event management company. Most bookings |
| Direct party | | | A customer who books for their own event. Rare, but allowed |
| Estimate | status `estimate` of `Booking` | quotation, quote | The price offer, before the customer confirms. One record with its booking, under one number |
| Follow-up | `FollowUp` | reminder | A call to make to the customer about an estimate, on a day. On screen the list of them is To call |
| Booking | `Booking` | order (alone), event (for the booking) | A confirmed order. It holds its pieces from its loading time to its expected back time. An estimate becomes a booking |
| Booked | | confirmed | A booking that holds its pieces and has not gone Out yet |
| Cancelled | | deleted, lost | An estimate or a booking called off before it went Out. Kept, with its reason; its pieces are free again |
| Event details | | | On a booking: event date, venue, setup date and time, loading time, expected back, site manager, service staff needed |
| For the godown | `Booking.for_godown` | | What the godown must know about a booking, like a long table to bring. Printed on its Loading Sheet. The booking's note is on no paper |
| Put together | `put_together` | merge | What the office does with a customer who was typed twice: all the bookings go to the right one, and the wrong one leaves every list |
| Booking line | `BookingLine` | | The pieces of one item on an estimate or a booking, at the rent of the day it was added. Not shown on screen: a page says the item |
| Status | `Status` | | Where a booking is: Estimate, Booked, Out, Back, Billed or Cancelled. Each change is a row (`StatusChange`), with who and when |
| Changes | `BookingChange` | | What was changed on a saved booking: what it was, what it is, who and when |
| Venue | `Venue` | hall, location | Where an event happens, with its map link. Typed once, picked after |
| Loading time | `loading_at` | | When a booking's load is due to leave the godown. The booking holds its pieces from then |
| Back, expected | `back_at` | return date | When a booking's pieces are due back in the godown. The booking holds them until then, and until they are counted if they are late |
| Trip | | | A booking's way from its loading time to its expected back time. Its pieces are looked at over the whole of it, from now on |
| Hand-over | `HandOver` | | Pieces that come back from one booking and go out to another soon after. Worked out from the loading and back times; nobody types it |

## Godown

| Say | In code | Never say | Means |
|---|---|---|---|
| Delivery and setup | | | Items leaving the godown, and the team arranging them at the venue |
| Loading Sheet | `loading_sheet` | printout, challan | The printed list for one booking: ticked while loading, carried to the site, checked on return |
| Copy 2, Copy 3 | `SheetPrint.copy` | version, revision | Stands on a Loading Sheet that was printed again because something on it changed. The one with the highest number is right |
| Sheet print | `SheetPrint` | | One print of a Loading Sheet, with who, when and a mark of what it held. Not shown on screen as a word |
| Out | `Out` | dispatched | A booking whose items have left the godown. The Godown Manager marks it in one step. In code, the row of one load that left |
| Mark Out | `mark_out` | dispatch | Saying that a load left, with what was really loaded. Undo Out takes a wrong one back |
| New time back | `give_time_back` | | A new expected back time for a load that is Out |
| Late | | overdue | A load from the day after it was due: not marked Out, or not counted. One that is Out shows Not back yet; one still Booked shows Not marked Out |
| Not marked Out | | | A booking still Booked from the day after its loading. Shown in red |
| Date passed | | expired | An estimate whose event has begun on an earlier day. It is not booked any more, until it gets a later day |
| Bill to make | | | What a booking that is Back shows to a role that sees money: its final bill is next |
| Not back yet | | overdue | A booking still Out from the day after it was expected back. Its pieces stay held until the return check. Shown in red, with how many days late |
| Back | | returned | A booking whose pieces came back and were counted. The final bill is next |
| Site manager | | | Leads the team at the venue. Works only from the Loading Sheet and does not sign in (Release 1) |
| Return check | `ReturnCheck` | | The Godown Manager counting the items that came back. Its count of one line is a `ReturnLine`. Count again puts a new one in its place |
| Second trip | | second load | Pieces added to a booking that is already Out, with their own Loading Sheet and their own Mark Out |
| Delivery list | `delivery_list` | delivery note | The items sent, for the customer to sign. No money |
| Missing | | lost | A piece that did not come back. Lost is only a reason for a count change, for a piece that is gone from the godown |
| Broken | | damaged | A piece that came back broken |
| Missing & Damage bill | `damage_bill` | | The paper of the missing and broken pieces of one booking, with their prices, sent to the customer before the final bill |
| Missing & Damage list | | | The missing and broken pieces of one booking, with their charges. The godown makes it; the office sends it with its bill |
| Came back | `GoneStep` | | Missing pieces that came later, whole or broken. In code, a step is one thing that happened to gone pieces after the count, also that they were charged or found |
| Recovered | step `came_back_whole` | | A missing piece brought back, or collected by our staff. No longer charged, and available again. On screen: came back whole |
| Gone | `GonePieces` | | Pieces of one line that are missing or broken after a return check: open, recovered or charged. On screen always the word itself, Missing or Broken |
| Given back (a borrowed item) | `GivenBack` | returned | Pieces of a borrowed item that their owner has again |
| Price of a borrowed piece | `BorrowedPrice` | | What one piece of a borrowed item costs when it is missing or broken, typed by the Owner or the Accountant. Not its rent, and not its cost to us |
| Charged | step `charged` | | A missing or broken piece added to the final bill at its purchase price, and taken out of stock |
| Found | step `found`, `mark_found` | | A charged piece that came back whole after its final bill, and is in the stock again. The charge stays |
| Borrowed item | `BorrowedItem` | sub-rental | An item taken from another event group for one booking. Not stock. On the estimate a customer gets, these stand under Other items |

## Accounts

| Say | In code | Never say | Means |
|---|---|---|---|
| Extra charges | `ExtraCharge` | expenses | Transport, Loading and unloading, Washing, and Setup and Service staff when billed apart. One typed total each, paid by the customer |
| Discount | `discount` | | An amount taken off the final bill. Decided only by the Accountant or the Owner, when the final bill is made |
| Round-off | `round_off` | roundup | Rounding the final amount, like 48,763 to 48,760 |
| Final bill | `FinalBill` | invoice, event bill | Rent, plus extra charges, plus missing and damage, minus the discount, plus or minus the round-off. A line of it is a `FinalBillLine`, and its number comes from the `BillCounter` of the branch and the year |
| Cancel a final bill | `cancel_final_bill` | delete, reopen | A final bill that was wrong counts no more, with why, and keeps its number. The booking is Back, and a new one is made |
| Payment | `Payment` | installment, advance (alone) | Any money received against a booking: an advance, the full amount, or one of several parts |
| Reference | `reference` | | What names a payment at the bank, like a cheque's number. Typed only when wanted |
| UPI | | Google Pay, GPay | Money paid from a phone app, like Google Pay or PhonePe. One of the ways a customer pays (`docs/MODULES.md`, point 19) |
| Balance | `balance` | due, outstanding | What is still to be paid: the final bill minus all payments |
| Billed | | | A booking whose final bill is made. It shows Balance due until the balance is 0, then Paid |
| Paid | | settled | A billed booking whose balance is 0, or below 0 when there is money to give back |
| To pay so far | `to_pay` | balance (before the final bill) | On a booking with no final bill yet: the rent and the extra charges saved, less what was paid. The balance comes with the final bill |
| Correct a payment | `correct_payment` | edit, delete | Mark a wrong payment, with why, and put the right one beside it. The wrong one stays, and counts in nothing |
| Give back, Keep, Move | | refund, transfer | The choices for money that is more than a booking owes: to the customer, as a cancellation charge (only on a cancelled booking), or to another booking of the same customer |
| Money to give back | `money_to_give_back` | credit, excess | What waits to be given back, kept or moved: paid on a cancelled booking or on an estimate whose date has passed, or above a final bill |
| Cancellation charge | kind `kept` | forfeit | Money kept from a cancelled booking. A row beside its payments, and no money received |
| Paper | | document, print | An estimate, a Loading Sheet, a delivery list or a bill, on the screen, as a file, or printed |
| Rent booked | `rent` | revenue | On the Overview: the rent of a month's events that are booked or later, with the rent of what was borrowed |
| Received | `received` | income (for the figure) | On the Overview: the payments dated in a month, less what was given back in it |
| To collect | `to_collect` | receivables, outstanding | On the Overview: every balance still to pay, added up as it is today |
| Overview | `overview` | dashboard, analytics | The Owner's page: what needs them, the month in money, and the items that earn most |

## People

| Say | In code | Never say | Means |
|---|---|---|---|
| User | `User` | account, login (for the person) | Someone who signs in: an Owner, Accountant, Office Staff or Godown Manager |
| Role | | group | A person's part in the business: Owner, Accountant, Office Staff or Godown Manager. It belongs to their membership, never to the user |
| Membership | `Membership` | | A user's place in the business, with their role. Not shown on screen |
| Permission | `permission` | power, right | Something a role may do, like change a rent. A page asks for a permission, never for a role (`docs/rules/roles.md`). Not shown on screen |
| Developer | `is_developer` | admin, platform staff | Runs the system for every business, in the Django admin. Never a member of a business |
| Staff | | | People who work for the business: setup crew, service boys, godown workers. Most never sign in. Release 2. Django's own `is_staff` only lets a person into the Django admin; it never means staff |
| Service staff | | | Catering boys or service boys sent to an event |
| Sign in | | log in | Start using the system |
| Sign-in code | `SignInCode` | password, PIN | A code that lets one device in, once: sent to an Owner's email, made by an Owner for one person on the Users screen, or made by the developer for an Owner whom no email reaches, a code by phone (`docs/rules/sign-in.md`) |
| Sign out | | log out | End the session on this device |
| Turn off | | delete, block | Stop a person's use of the system: every device of theirs is signed out, and no code works for them. Their past work stays. Turn on lets them use it again, with a new code |
| Start page | | home page | Where a person lands after signing in, and where a state page's button leads: Home, for every role (`docs/SCREENS.md`) |
| More | `more` | menu, hamburger | The fifth tab on a phone, for a role with more than five sections: a short list of the rest (`docs/SCREENS.md`) |
