# Rules: godown

The rules of Godown out and return (`docs/MODULES.md`): the Loading Sheet,
Out, the return check, the missing and broken pieces. Built in stage 3
(`docs/PLAN.md`). Who may do what: `docs/rules/roles.md`. How papers print:
`docs/rules/papers.md`. Look: `docs/DESIGN.md`, Godown and Return check.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.
- The Godown Manager sees no money anywhere, except the rents on Stock.

## The timetable

- **GODOWN-1** The Godown page is a timetable: what is late first, then each
  of the 8 days from today on, its loads in the order of the clock, going out
  and coming back. A day with no load is left out, except today and tomorrow.
- **GODOWN-2** A load is late from the day after it was due: a booking not
  marked Out, or not counted (Not back yet). On its own day it stays in that
  day's list.

## The Loading Sheet

- **GODOWN-3** One paper serves the whole trip: ticked while loading, checked
  at the venue, and counted against on the way back. It holds no money.
- **GODOWN-4** Its lines follow the categories in their order, then the
  item's name, with borrowed items last. The return check follows the same
  order, so the count is read straight down the paper.
- **GODOWN-5** It says when it was printed. Each print is kept, with who and
  when: a tap on Print, Download or Share, never a look at its page. A later
  tap on a page that stayed open is a print of its own, and only a double tap,
  or a second try in the same minute, is not. The browser's own print keeps
  nothing, so it gives a line that says which button to use. When
  something on it changed after its last print, the booking, the Godown page
  and Mark Out all say so and ask for a new print, which is marked Copy 2, and
  so on. The highest copy is always the right one: a sheet that changed back
  after Copy 2 was printed is Copy 3. A change of what is not on it, like a rent or
  the note, asks for nothing, nor do new Business details, which are only its
  top. A print of a sheet that did not change keeps its number. That
  is asked only until the booking is Out: the paper that left is then the
  right one, and is not printed again. A second trip asks only for its own
  sheet, and its copies are counted on their own. An older paper never stops a
  load.

## Out

- **GODOWN-6** A booking is marked Out in one step when every line loaded in
  full.
- **GODOWN-7** A line that loaded fewer or more pieces is put right in the
  same box, down to 0. The booking keeps the loaded count, and the customer
  pays for that; pieces sent as spares are taken off with the discount. The
  change is kept (BOOK-17), and a booking it leaves short is named. A load of
  no piece at all is no load. When the booking changed after the box was
  opened, nothing is saved, and the box shows the load as it is now, with only
  the counts that this person typed (BOOK-16).
- **GODOWN-8** Mark Out is never refused because of the count: the truck is
  real. When the system has fewer pieces in the godown than were loaded, it
  says so and asks for a stock count.
- **GODOWN-9** The last Mark Out can be undone until the return check. Undoing
  the first makes the booking Booked again; undoing a second trip's leaves it
  Out, with that load waiting. Its lines get their earlier pieces back. It is
  never refused; when it leaves this booking short, the page says by how
  many. Both steps are kept.
- **GODOWN-10** The office or the Godown Manager can give a new expected back
  time to a load that is Out (AVAIL-15).

## A second trip

- **GODOWN-11** Pieces added to a booking that is Out are a second trip. It
  has no loading time of its own, so it stands first under today on the
  timetable, and is never late. It has a Loading Sheet of only those pieces
  and its own Mark Out. The office adds them with Edit on the booking, which
  says how many are available for a second trip, from now until its time back,
  counting those that wait for it already. Until they leave, the office can
  lower them or take them off, never below what is Out, and every role reads on
  the booking's page what still waits. The return check counts
  everything that was marked Out, together; while a second trip still waits, it
  asks first to mark it Out or take it off.

## The return check

- **GODOWN-12** Every line is counted: all of it came back, or how many came
  back and how many of those are broken. Nothing is filled in beforehand,
  because people then save without counting. A piece that is broken is among
  those that came back.
- **GODOWN-13** A line never comes back with more pieces than went out. The
  count is saved only when every line is counted. While one is not, the page
  names the first one that is left and leads to it, and a line whose broken
  pieces are not typed yet says so.
- **GODOWN-14** The counts stay on the device while they are typed, so a
  lost signal or a closed page loses nothing. They leave it when the save
  went through, and not when the person was signed out meanwhile. When what
  went out changed meanwhile, only that line is counted again. When the first
  Mark Out was undone and the booking left again, it is another load, and
  every line is counted again.
- **GODOWN-15** Saving makes the booking Back. A piece that did not come
  back is Missing; one that came back broken is Broken. Every other piece is
  available again at once.
- **GODOWN-16** Each missing or broken row keeps the item's purchase price
  of that day, so the list the office sends and the final bill say the same.
  If the item had none, the price set later counts.
- **GODOWN-17** The count can be done again until the final bill, while no
  piece of it was marked as come back. The first count is kept and marked. A
  count of somebody else is never replaced unseen: the page names who counted
  meanwhile, and asks once more. It never says that fewer borrowed pieces came
  back whole than their owner has again (BORROW-4). It is saved also when pieces
  of it went out again meanwhile. When more are then out, missing or broken than
  the stock has, the page says so and asks for a stock count, as Mark Out does
  (GODOWN-8).
- **GODOWN-18** When a load comes back in two trips, it is counted at the
  first. What comes later is marked as come back (GODOWN-19).

## Missing and broken

- **GODOWN-19** When missing pieces come back, some or all, the godown types
  how many are whole and how many are broken. The whole ones are Recovered:
  not charged, and available again. The broken ones become Broken, at the
  same price, and are charged. An empty number is none.
- **GODOWN-24** That can be undone until the final bill, for a wrong tap. The
  pieces are then missing again. Both steps are kept. Whole and broken ones
  that were typed together are undone together, and a borrowed piece that its
  owner has again is not missing: undo that first. It cannot be undone while fewer
  of our pieces are in the godown than it says came back whole: the others are
  out or gone again, so they really came back. Once enough are in the godown, it
  can be undone.
- **GODOWN-20** Missing and broken pieces stay open until the final bill,
  which charges them (BILL-10). There is no fixed waiting time.
- **GODOWN-21** After the final bill, a charged piece that comes back is put
  right in one of two ways: cancel the bill and make it again; or keep the
  charge and mark the piece Found on the booking, which adds it to the stock
  with a count change. Only a missing piece that came back whole is Found: a
  broken one stays charged, and out of the stock. A borrowed piece marked Found
  changes no count, because it was never our stock, and its owner waits for it
  again (BORROW-4). A wrong tap can be undone while the bill counts: the piece
  leaves the stock again. While fewer pieces are in the godown than that takes, it
  is refused, as in GODOWN-24.
- **GODOWN-22** The office sends the Missing & Damage bill, from the card
  Missing and broken on the booking's page. It cannot be sent while an item on it
  has no price; the card names the item, and says of a borrowed one that it is
  borrowed, because it often has the name of an item of ours.
- **GODOWN-23** A borrowed piece that is missing or broken has no purchase
  price of ours. The Owner or the Accountant types what one costs on the
  booking, from the return check on. Both bills use that price, and wait for
  it as in GODOWN-22. It is charged with no count change, because it was
  never our stock.
