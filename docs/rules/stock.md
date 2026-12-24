# Rules: stock

The rules of Stock (`docs/MODULES.md`): the items the business rents out, how
many pieces it owns, and what each costs. Built in stage 1 (`docs/PLAN.md`);
what needs bookings is finished in stage 2: STOCK-9 and STOCK-10 with real
loads, STOCK-13 on saved lines (BOOK-7), and who has the pieces on the item
box. What is free on a day:
`docs/rules/availability.md`. Who may do what: `docs/rules/roles.md`. Look:
`docs/DESIGN.md`, Stock.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.

## Items

- **STOCK-1** An item has a name, one category, a rent, a purchase price
  and a photo. The purchase price and the photo may be empty. Two sizes are
  two items, because their rent and price differ. A rent or a purchase price
  is above 0. An item can be added before its pieces come, with a count
  of 0.
- **STOCK-2** An item belongs to the whole business; its pieces are counted
  per godown. With one godown, nobody sees its name or chooses one (BUS-9).
- **STOCK-3** A name is used once in the business, whatever the case of its
  letters and the spaces at its ends or between its words. What nobody can see
  is not part of a name, so two items do not look the same. Only a joiner
  inside a Malayalam word stays, because some letters need it. While a name is
  typed, items with nearly the same name show, so nothing is added twice: the
  ones that share two of its words, or its only word. One shared word of many,
  like steel, is not nearly the same.
- **STOCK-4** The categories are made with the business, in a fixed order:
  Counters, Serving Vessels, Cloths, Premium. Each has a sign, which stands
  for an item with no photo. The order is the order of every list and of
  the Loading Sheet.
- **STOCK-5** An item is never deleted. With no pieces left it stays, with
  a count of 0, so past bookings and bills stay true.

- **STOCK-24** Every new name of an item is kept: what it was, what it is, who
  and when. So it can be found when an item was renamed and added again at a
  lower rent, which goes round ROLE-15. No screen shows the names yet: the
  design of the item's box is approved without them, and a place for them is
  still to be decided.

## The count

- **STOCK-6** The pieces owned are the sum of the item's count changes.
  Nobody types the total, and it never goes below 0.
- **STOCK-7** A count changes only through a count change: how many pieces
  in or out, why, who and when, with a note if wanted. Why is picked from a
  list. In: bought new, found in a count. Out: broken or worn out, lost,
  counted fewer. The system adds four of its own: first count, when an item
  is added; charged on a final bill; final bill cancelled, which puts the
  charged pieces back (BILL-13); and came back after its bill (GODOWN-21).
- **STOCK-8** A count change is never changed or deleted. A wrong one is
  put right by the opposite one.
- **STOCK-9** Only pieces that are in the godown now can be taken out: the
  pieces owned, less those out at events and those missing or broken.
- **STOCK-10** Taking out pieces that leave a booking short is allowed,
  because the pieces are really gone. Before the save, a red warning names
  the first day that is short, and by how many. It says that Home shows it in
  red only when an event there will be red (AVAIL-17). A save sent before the warning
  could show, like a quick tap on a weak signal, or because another person
  changed the count meanwhile, comes back with it and saves nothing; the next
  tap saves.
- **STOCK-11** Every count change shows on the item's box, newest first,
  with the pieces in stock after it.
- **STOCK-12** Two changes to one item at the same moment meet at a lock on
  the item, so the count is never wrong.

## Rent and purchase price

- **STOCK-13** A new rent is for lines added from then on. Every saved
  estimate and booking keeps the rent it was made with.
- **STOCK-14** Every change of a rent or a purchase price is kept: which
  one, what it was, what it is, who and when. The changes show on the item's
  box, newest first. A wrong purchase price can be emptied again, when the right
  one is not known.
- **STOCK-15** The purchase price, its changes, and the total the stock was
  bought for are left out for a role that may not see them (ROLE-12). They
  are never sent to the browser and hidden there.
- **STOCK-16** An item with no purchase price is named to the Owner and the
  Accountant at the top of Stock: a broken or missing piece is charged at
  it (BILL-9). With more than eight, the first eight are named and the rest
  counted; each one also says it on its own row.

## Photos

- **STOCK-17** The phone makes a photo smaller before it is sent, so it
  goes through on a weak signal. A Save tapped before the small photo is ready
  waits for it, then goes by itself. The server checks that it is a real
  picture, makes it again in its own two sizes, and leaves out everything
  else in the file, such as where it was taken.
- **STOCK-18** Lists show the small size only. The big one loads when the
  item is opened. The phone keeps both, so a list costs nothing the second
  time.
- **STOCK-19** A file that is not a picture is refused beside its box, and
  nothing typed is lost. Its box is then empty, so the next tap on Save
  saves the item with no photo: an item never waits for its photo.
- **STOCK-23** An item has one photo. A new one takes the place of the old
  one, which is not kept: it says nothing about a booking or money. It
  cannot be taken away with no new one in its place.

## Finding

- **STOCK-20** The search finds an item when every typed word is in its
  name or its category, in any order. The chips show one category each,
  with how many items match.
- **STOCK-21** When nothing matches in the chosen category but something
  does in another, the page says so, with a way to look there.

## Loading the first list

- **STOCK-22** The developer can load the first stock list from a file (CSV,
  saved from a spreadsheet), through the same checks as Add an item. An Owner's
  email names the business, and that Owner stands as who on each first count. A
  wrong row stops the whole load, and every wrong row is named at once by its
  row number, so a list is never half loaded. A name that is in the stock
  already is a wrong row, so a list loaded twice never doubles the stock.
  Amounts are read as they are written, never as a float.
  - Read as it is: the columns in another order, a space too many, an empty
    row, an empty purchase price, and the mark, the line ends and the
    semicolons of Excel.
  - Refused: a comma in an amount, a column that is missing or not known, and a
    question mark in a name, because a spreadsheet writes one in place of a
    Malayalam letter it could not save.
  - Names that are nearly the same (STOCK-3) are not pointed out: a list has
    many of them on purpose, like one dish in three sizes.

## Not built now

- Hiding an item that is no longer used.
- Moving pieces between two godowns, until a second godown exists.
- What goes with an item (a lid, a stand), as a line on the Loading Sheet:
  proposed to the developer, because it changes the approved item form.
