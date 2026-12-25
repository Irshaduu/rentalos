# Rules: papers

The rules of everything that is printed or shared: the estimate, the Loading
Sheet, the delivery list, the Missing & Damage bill, and the final bill.
The estimate is built in stage 2, the others in stage 3 (`docs/PLAN.md`).
How they are made: ADR-0023. Look: `docs/DESIGN.md`, Printing.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.

## Every paper

- **PAPER-1** A paper looks the same on the screen and in its file: both come
  from one template, and its figures from one selector.
- **PAPER-2** It is A4, black on white, in large type, and needs no colour
  printer. A date, a phone number or an amount never breaks over two lines.
- **PAPER-3** Its top shows the business's name, address and phone numbers,
  and its logo when there is one. They come from Business details, as they
  were when the paper was made: a bill made last month never changes.
- **PAPER-4** On a longer paper, the column names repeat on each page, a row
  is never cut in two, the total stays with the last row, and each page says
  its number and which paper it belongs to, with that paper's number.
- **PAPER-5** Amounts have two decimals, so a customer can add up a column.
- **PAPER-6** A phone shares the file itself through its own share menu, so
  it goes straight into WhatsApp. A laptop opens or saves it. The system
  never sends anything by itself. A page kept on an iPhone's Home Screen has
  only Share, because a file opened there has no way back.
- **PAPER-7** The file's name says what it is, its number and whose it is,
  in plain letters.
- **PAPER-8** A paper is made only for a role that may send or print it
  (`docs/rules/roles.md`), and only from records of that business.
- **PAPER-9** Making a paper reads only our own files. A typed name or note
  can never make the server fetch an address.

## Each one

- **PAPER-10** The estimate: its number and day, the customer, the event, its
  date and venue, each item and borrowed item with its pieces, rent and amount,
  the rent in all, and the business's own line at the foot. It says that
  transport, loading, washing and staff are added when needed. What was
  borrowed stands last, under Other items, and nothing on the paper says that
  it is borrowed, whose it is or what it costs us: the customer may be an event
  company too. Its day is the day the paper is made, because its figures are
  those of that day. An estimate that was booked or cancelled has no such paper
  any more: its address leads to the booking's page.
- **PAPER-11** The Loading Sheet: the booking's number, the customer, the
  event, the venue with its contact, the loading, setup and back times, the
  site manager, blank lines for the vehicle and the driver, what the office wrote
  for the godown (BOOK-19), when there is something, and each item with the pieces
  sent and boxes for Loaded, Site check, Came back, Broken and Notes. Three
  places to sign, and when it was printed. A contact or a
  site manager that is not known yet is a blank line too, and so is the
  loading time of a second trip, which has none (GODOWN-11). No money.
- **PAPER-12** The delivery list: the items, borrowed ones too, and the
  pieces really sent, on all trips together, for the customer to sign. The
  borrowed ones stand last, as Other items, with no word about whose they are.
  It is there from the first load that left. No money.
- **PAPER-13** The Missing & Damage bill: its booking's number and day, the
  customer, the event, its date and venue, each missing or broken item with what
  happened to it, its pieces, the price of one and the amount, and the total. When
  a piece is missing, it asks the customer to bring it back before the final bill,
  if they find it. A borrowed piece stands on it with no word that it is borrowed
  or whose it is. Its day is the day it is made, because it holds what is still
  open then. Only a booking that is Back, with something still open, has this
  paper: the final bill charges the same pieces, so after it the address leads to
  the booking's page.
- **PAPER-14** The final bill: its number and day, the booking's number, the
  customer, the event, every line of the frozen copy (BILL-11), the
  discount, the round-off, the total, each payment, the balance, and how to
  pay. Each line has its pieces, the price of one and the amount. What was
  borrowed stands as Other items, as on the estimate (PAPER-10). Its lines are
  those of the day it was made; the payments and the balance are those of the
  day it is printed. How to pay and the business's own line, which often asks for
  the money, are left out once nothing is to pay.
- **PAPER-15** A cancelled bill's paper says Cancelled across its top. It has
  no payment, no balance and no line that asks for money, because nobody owes it.

## Business details

- **PAPER-16** Only the Owner changes the business's details: the name on the
  papers, the address, two phone numbers, the logo, how to pay, and one line
  each for the foot of an estimate and of a bill. Each save is kept, with
  who and when, and saves only what the person changed. A save that changes
  nothing is not kept.
- **PAPER-17** Until they are filled in, a paper shows the business's name
  only, and the Owner is reminded on the Overview.
- **PAPER-18** The logo is a PNG or a JPEG file, checked like an item's photo
  (STOCK-17). The system makes its own PNG from it, at most 800 by 400
  pixels, with sharp edges, and its clear parts stay clear. Nothing else of
  the file is kept. A paper prints it at most 56 mm wide and 20 mm high, and
  the page shows it as big. Every role may see it, because it stands on every
  paper.
