# Rules: customers, estimates and bookings

The rules of Customers, Estimates and follow-ups, Bookings and Borrowed items
(`docs/MODULES.md`). Built in stage 2, and what needs the godown or the bills in
stage 3 (`docs/PLAN.md`).
What a booking may take from the stock:
`docs/rules/availability.md`. Who may do what: `docs/rules/roles.md`. Look:
`docs/DESIGN.md`.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.

## Customers

- **CUST-1** A customer has a name, a kind (event company or direct party),
  a phone number and a place. Only the name is needed.
- **CUST-2** A phone number belongs to one customer of the business. When it
  is typed again, the page names who has it, with a way to pick them.
- **CUST-3** Two customers may have the same name. Every list shows the
  place beside it.
- **CUST-4** A customer is found by name, place or phone number, however the
  number was typed.
- **CUST-5** A customer can be added in the middle of an estimate, without
  losing what was typed there.
- **CUST-6** A customer's page shows every booking of theirs, newest first,
  and what they still owe over all of them, to a role that sees money: every
  balance of theirs. Money to give back on another booking is not taken off, until
  somebody moves it. The list of customers says it too.
- **CUST-7** A customer is never deleted.
- **CUST-8** When a customer was typed twice, the office picks the right one
  on the wrong one's page. All its bookings and homes go to the right one,
  whatever their status, kept with who and when. So does its phone number,
  when the right one has none. When both have a home with the same name and
  town, the bookings take the right one's home, which takes the other's map
  link when it has none. The wrong one is marked, holds no number any more,
  leaves every list, and takes no new booking. It is never put together a
  second time, nor picked as a right one. A bill already made keeps the name it
  was printed with.

## Venues

- **VENUE-1** A hall or a place is saved once, with its name and its town,
  and picked after. The same name in the same town is the same venue.
- **VENUE-2** A customer's own home is a venue of that customer only. It is
  offered on their bookings, never on another customer's.
- **VENUE-3** The map link is saved on the venue, so every booking there has
  it. Only a Google Maps link is taken: what Share gives on a phone, or the
  address of a place in a browser. One that leads out of the maps, to a page
  that sends people on to any site, is refused. When a phone shares the name of the place
  with it, only the link is kept. A wrong one is changed there too.

## One record, one number

- **BOOK-1** An estimate and its booking are one record, with one number
  from the first estimate to the final bill. Numbers start at 1001 in each
  branch and go up by one. A number is never used twice, and a save that
  fails uses none.
- **BOOK-2** A record is Estimate, Booked, Out, Back, Billed or Cancelled.
  Each change of status is kept as a row: what, who and when. Date
  passed, Not marked Out, Not back yet, Bill to make, Balance due and Paid are
  worked out, never saved.

## Making an estimate

- **BOOK-3** An estimate needs a customer, the event's name, its date, and
  at least one item or borrowed item. The date of a new one is never in the
  past, a saved one is never moved to a day that has passed, and no date is more
  than two years ahead. The venue can wait until it is booked.
- **BOOK-4** The times are filled in from the event: the setup at 4:00 PM the
  day before, the loading 2 hours before the setup, back at 11:00 AM the day
  after the last day. The office can change each. When the event moves to
  another date, every time moves with it by the same number of days, and so does
  its last day. The page shows them moved before the save, and what it shows is
  what is saved.
- **BOOK-24** When a filled-in loading time has already passed, as for an
  event tonight, the loading becomes the next full hour and the setup 2 hours
  after it, and the times stand open so the office sees them. From 11:00 PM on
  the event's own day it becomes 11:59 PM, because the next full hour is after
  the event (BOOK-5). A new record is never saved with a loading time in the
  past: when the filled-in one passes while the form is open, the save says so and
  shows the next one first.
- **BOOK-5** The times are in order: loading, then setup, then back; and the
  event's days are between loading and back.
- **BOOK-6** An event over several days has a first and a last day, and pays
  its rent once.
- **BOOK-7** Each item is on a booking once, with its pieces. Its rent is
  copied from the stock when it is added, and is never typed or changed
  there, so nobody can give a hidden discount. One that was taken off and is put
  back is added again, at the rent of that day.
- **BOOK-25** One estimate holds at most 300 items and 30 borrowed items, so
  its form is never too long to send. One more is refused when it is added, and
  by the save, because two people can each add the last one. Nothing that was
  typed is lost.
- **BOOK-8** The form shows, for each item, how many are free over this
  booking's own trip, as soon as the pieces or the times change.
- **BOOK-9** An estimate can be saved while an item is short. It says so,
  and it cannot be booked until the shortage is gone: fewer pieces, other
  times, or borrowed pieces. The pieces can also come free while the form is
  open, so a short item can be looked at again with one tap.
- **BOOK-10** An estimate can be made as a copy of any earlier one, with
  that customer and those items, at today's rents.
- **BOOK-11** The estimate goes to the customer as a paper
  (`docs/rules/papers.md`). The day of the first tap on Share, Download or
  Print is kept as the day it was sent, and the paper's page says it. Opening
  the page, or making the file ready, does not count.

## Follow-ups

- **FOLLOW-1** A new estimate gets a follow-up by itself: in 2 days, or
  tomorrow when the event is less than 7 days away, and never after the event's
  day. When the event moves nearer than the next call, that call moves to the
  event's day. An estimate has at most one open follow-up.
- **FOLLOW-2** After a call, the person says what the customer said, if
  wanted, and when to call again: a day from today to the event's day. A usual
  day is one tap, any other is typed, and the last one chosen counts. That
  closes this follow-up and opens the next.
- **FOLLOW-3** The calls due today or earlier stand first on Bookings,
  oldest first, for the roles that make estimates.
- **FOLLOW-4** Making it a booking, or cancelling it, closes its follow-up.
- **FOLLOW-5** An estimate whose event date has passed leaves the calls and
  the open list. It stays under Estimates, marked Date passed.

## The list

- **BOOK-26** The list of bookings shows everything that still waits for work.
  What is over (Billed, Cancelled, and estimates whose date has passed) grows for
  good, so it comes in parts, the newest first: whole months, with at least 100
  events together when there are that many. A button says how many more there are,
  and shows the next part under the last one. The chips and the search count all of them.

## Making a booking

- **BOOK-12** An estimate becomes a booking in one step. Availability is
  checked again under a lock (AVAIL-13, AVAIL-16). It needs a venue, an event
  date that has not passed, and a time back that is still to come.
- **BOOK-13** When the customer says yes on the first call, the form saves
  it as a booking at once, with the same checks.
- **BOOK-14** A double tap, or a save sent again on a weak signal, never
  makes two records. When a page that made one already is sent with something
  else typed, like a second tab opened from the same link, nothing is saved and
  nothing is lost: the form comes back as it was typed, names the one that was
  made, and its next save makes another one.

## Changing one

- **BOOK-15** An estimate, and a booking that is Booked, can be changed in
  everything. Once it is Out, only the event's name, the site manager, the
  service staff, the contact, the note, what is for the godown and the time back
  can change, and pieces can be added for a second trip (GODOWN-11). Of a
  borrowed item that left, only its cost to us can. Once it is Back, its pieces
  and its time back never change. Once it is Billed, nothing does, except its customer,
  with that customer's home, when two are put together (CUST-8), and two
  things about a borrowed item that are on no bill: that it was given back
  (BORROW-4), and its cost to us.
- **BOOK-16** A save changes only what this person changed, so two people on
  one booking never undo each other's work. When both changed the same
  line, or the same box of a borrowed item, the page says what that box holds
  now and saves neither by guess. What this person typed stays there, and the page
  says that the next save keeps it. It does not say so when the next save would
  not: the box can change no more, or somebody took the borrowed item off and
  this person typed no new count for it. When both changed the same box of the event's
  details, the later one stays, and both are in the changes (BOOK-17). When a
  load left, was counted or was undone while the page was open, no pieces are
  saved either: the page shows what can still change now, with what this person
  typed there, and names what was not kept.
- **BOOK-17** Every change to a saved booking is kept: who, when, what it
  was and what it is now. The booking page shows them, behind one tap.
- **BOOK-18** An item taken off stays on the record with 0 pieces, and shows
  on no list, paper or sum.
- **BOOK-19** The event details also hold the site manager, how many service
  staff are needed, a contact at the venue with a phone number, and a note.
  None is needed to save. The note shows to every role that opens the booking,
  the godown too, so no price is written in it, and the form says so (ROLE-18).
  What the godown must know, like a long table to bring, has a box of its own, For
  the godown. What is typed on several lines stays so. It is printed on the Loading
  Sheet (PAPER-11), and the form says so, or that the load has left: then only the
  sheet of a second trip prints it. The note is on no paper.

## Cancelling

- **BOOK-20** An estimate, or a booking that has not gone Out, can be
  cancelled, always with a reason from a list, and a note if wanted. It is
  kept and marked, and its pieces are free at once.
- **BOOK-21** Money already paid on it waits in Accounts for the Owner or
  the Accountant (BILL-22). The person who cancels is told so. The booking's page
  then never says that something is to pay: its rent and its extra charges stand
  as what they were before it was cancelled.
- **BOOK-22** A cancelled one is never booked again. A copy makes a new one
  (BOOK-10). One that was never booked is still called an estimate, on its page,
  in what is said about its money, and where that money waits (BILL-22). A list
  of payments, and a row of money that names another one, say booking for both.

## The first day

- **BOOK-23** The office starts to rely on availability on a day when no load
  is out, with every booking already promised typed in first. If a load is
  still out, its booking is made with the real days of its event, and the godown
  marks it Out at once. Its pieces are still owned, so they stay in the count of
  Stock (STOCK-6). A day that has passed becomes today, because a new
  booking is never in the past (BOOK-3). A rent promised before then that is lower than the
  list is kept in the client's notebook with the booking's number, and taken off
  as a discount on the final bill. It is never written in the note (BOOK-19).
  What a customer still owes for an event before that day is not typed in: it stays
  in the notebook and in Tally until it is paid (`docs/MODULES.md`, point 27).

## Borrowed items

- **BORROW-1** A borrowed item is a line on one booking: its name, whose it
  is, its pieces, its rent to the customer, and its cost to us if known.
- **BORROW-2** It is never stock, and never changes availability.
- **BORROW-3** It shows on the Loading Sheet and the return check in its own
  group, last, with whose it is, so it is not forgotten.
- **BORROW-4** The godown marks how many pieces were given back to their
  owner, with who and when. The Godown page shows the line until the rest
  are given back. It starts with the return check, because only then it is
  known how many came back. Pieces missing or broken in it are not waited
  for, until they come back whole. A wrong tap can be undone, and both steps
  are kept.
- **BORROW-5** From a short line, one tap makes a borrowed line with just
  the pieces that are missing, at the item's rent. The item's own line goes
  down by the same number, so each piece is charged once and the line is no
  longer short.
- **BORROW-6** Its cost to us is on no paper and on no bill. It shows only on
  the booking's page, to a role that sees money (ROLE-18), with what is left:
  the rent and the charges, less the cost of what was borrowed. When no cost is
  known, it says Not known yet, and never 0.

## Home

- **HOME-1** Home shows the same to every role: the month calendar, then
  every event that is Booked or Out and whose last day is today or later, by
  its first day. One that has already begun stands under today. No money. The
  pieces of an event count the borrowed ones too, as on the booking's page.
- **HOME-2** The events come in parts of 2 weeks. A button says how many
  more there are, and loads the next part. A part with no event in it is passed
  over.
- **HOME-3** On the calendar a day counts each event that is on that day, so
  an event over several days counts on each of them. Estimates and cancelled
  ones never count. For the Godown Manager a day on Home counts the loads that
  go out or come back. A load that has left stands on the day it left, and one
  that is counted on the day it came back; the others on the day they are due.
  One that nobody marked Out cannot have come back: on a past day it stands
  only on the day it was due to leave.
- **HOME-4** A past day is plain, unless something is still open for this
  role: a late load (GODOWN-2), on the day it was due, or a bill to make or a
  balance, on the event's day (the roles that see money). A late load is for
  the Owner and the Godown Manager: one not back yet shows on the day it was
  due back, and one that nobody marked Out on the day it was due to leave. When
  both are true, the load's sign shows. For the Godown Manager a past day
  counts only the loads that are still open.
- **HOME-5** The next step in the details box shows only to the roles that
  do it, on the day it is due or after. A Loading Sheet that is not right any
  more is said beside it (GODOWN-5). Mark Out opens over Home, and the details
  box comes back after it. Once a load left, the way to its delivery list
  stands at the loading (ROLE-26).
- **HOME-6** A tap on a day opens a box with that day: the loads for the
  Godown Manager, the events for the others, and for the Owner also a late
  load that was due then (HOME-4). Each row opens its booking, and names a
  balance that is due to a role that sees money.
- **HOME-7** The calendar starts on Monday and goes 6 months each way, with a
  way back to today, which has a ring. A busier day is a darker gold, and its
  count stands in the corner. On Availability it counts the events for every
  role, starts at this month and goes on to the last day that can be picked
  (AVAIL-11), and a past day is plain, with no link. There the ring is on the
  picked day, which is today until another one is picked.
- **HOME-8** A load that nobody marked Out says so in red on its card and in its
  details box, at the loading, to every role, from the day after it was due
  (GODOWN-2). On the day itself it is plain: it can leave any moment.
