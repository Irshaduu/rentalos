# Rules: bills and payments

The rules of Accounts and bills (`docs/MODULES.md`): the extra charges, the
final bill, the payments and the balance. Built in stage 3 (`docs/PLAN.md`).
Why nothing about money is ever changed in place: ADR-0024. Who may do what:
`docs/rules/roles.md`. Look: `docs/DESIGN.md`, Accounts and Final bill.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.

## Amounts

- **BILL-1** Every amount is rupees and paise, exact, never a float. A
  typed amount has at most 2 decimals; more is refused, never rounded.
- **BILL-2** The server adds up. A page shows an amount; it never works one
  out.

## The final bill

- **BILL-3** The final bill is: the rent, plus the rent of borrowed items,
  plus the extra charges, plus the missing and broken pieces, minus the
  discount, plus or minus the round-off.
- **BILL-4** The extra charges are transport, loading and unloading,
  washing, setup, and service staff. Each is one typed total for a booking.
  An empty one is not on the bill. They can be saved before the bill is
  made, from the moment the customer said yes, and that makes no bill.
- **BILL-5** The discount is typed by the Accountant or the Owner, from 0 up
  to the sum before it.
- **BILL-6** The round-off is picked, never typed: down to the nearest 10
  rupees, none, or up. It comes after the discount.
- **BILL-7** A final bill is made only for a booking that is Back, and a
  booking has at most one that counts.
- **BILL-8** Making it asks first, with the total and what it does. If
  anything moved since the person saw that total, nothing is saved and the
  new total shows. That is so too when the lines moved and the total is the
  same by chance, and on a page from before another bill was made and cancelled.
  It is so too when somebody else saved another amount for a charge that this
  person typed. The total does not show that, so the page names the charge, with
  both amounts.
- **BILL-9** It cannot be made while a missing or broken piece has no price.
  The page names the item. An empty price is never read as 0. Nor can it be
  made while it would take more pieces of an item out of the stock than are
  counted: the page names the item, and the missing pieces are first added as
  found in a count. A line whose amount is too high to be saved stops it too, and
  is named.
- **BILL-10** Making it charges every missing and broken piece still open:
  each becomes Charged, and leaves the stock with a count change.
- **BILL-11** The bill keeps its own copy of every line, name and price, and of
  the customer, the event, its days and the venue, so nothing that changes later
  changes a bill.
- **BILL-12** Its number comes when it is made: the financial year, then a
  count that starts at 1 in each branch and each year, like 26-27/0001. No
  number is skipped or used twice. Its date is the day it is made.
- **BILL-13** A final bill can be cancelled, with a reason from a list. It
  is kept with its number and marked Cancelled. The booking is Back again,
  its charged pieces are open again and back in the count, and its payments
  stay. A charged piece already marked Found (GODOWN-21) becomes Recovered
  instead, and is not counted twice. A new bill takes the next number. The
  extra charges are still there for it, and the discount and the round-off are
  filled in as they were on the cancelled one.

## Payments

- **BILL-14** A payment is money received for a booking: the amount, the
  day, and the way (cash, UPI, bank transfer or cheque), with a reference if
  wanted, like a cheque's number. It can come at any status except
  Cancelled, before or after the bill.
- **BILL-15** A payment made in two ways at once is saved as one row for each
  way, in one save, so the cash and the bank money each add up alone. Each way
  has a reference of its own.
- **BILL-16** Its day is never in the future, nor before the year 2000, which
  is only a year typed short. A page left open past midnight asks again.
- **BILL-17** The balance is the final bill, less what was received, plus
  what was given back. It is worked out from the rows each time.
- **BILL-18** After the bill is made, a payment above the balance is refused,
  with the balance named. Before it, any amount is taken, because nothing is
  final yet. The booking's page then says what is still to pay so far: the
  rent and the extra charges saved, less what was paid, or how much was paid
  above it. What is missing or broken is not in it, because it can still come
  back. A right payment in the place of a wrong one can always be as much as that
  one was, so the way or the day of an old payment can be put right also when
  there is money to give back.
- **BILL-19** A payment is never changed or deleted. A wrong one is
  corrected: the old row stays, marked, with who, when and why, and the right
  one stands beside it. The why is picked from a list. A cheque that came back,
  a payment for another booking and one typed twice are corrected the same way,
  with no right one beside them, and the money is owed again. A payment on a
  cancelled booking can be corrected too.
- **BILL-20** Two payments at one moment never take the balance below 0, and
  a payment sent twice is saved once.

## Money to give back

- **BILL-21** When more was paid than the final bill, the booking is Paid, and
  says how much there is to give back. That waits in Accounts, to give back
  or to move to another booking of the same customer. It cannot be kept.
- **BILL-22** Money paid on a cancelled booking waits in Accounts until all
  of it is given back, kept, or moved to another booking of the same
  customer. Each time, the Owner or the Accountant chooses, for all of it or
  a part. A booking that takes it is not cancelled, and after its final bill it
  takes at most its balance (BILL-18). An estimate whose date has passed is not
  offered. Money paid on such an estimate waits in the same way, because nobody
  can book it any more, and its page never says that something is to pay. It is
  given back or moved. To keep it, the estimate is cancelled first, by who may
  do that (ROLE-23). When the estimate gets a later day instead, it can be
  booked again, and its money waits no more.
- **BILL-23** Money kept is a row of its own kind beside the payments. It
  shows as a cancellation charge on that booking, so its money adds up to 0
  like any other, and it is in no sum of money received. It stands only on what
  was cancelled, which is never booked again (BOOK-22): the customer is never
  asked a second time for money that was kept. Money moved is two
  rows, out of one booking and into the other, saved together, and each says
  which booking the other one is. Both are dated the day they are saved.
- **BILL-26** Money given back, kept or moved can be corrected like a payment:
  marked, with who, when and why. Both rows of a move are marked together.
  The money then waits in Accounts again, so no right one stands beside it. When
  nothing waits on that booking any more, like on an estimate that got a later
  day, the money counts as paid there again (BILL-22). Its list of reasons has one
  more: it was decided otherwise.
- **BILL-27** A payment cannot be corrected while more than what is left was
  already given back, kept or moved from its booking. The page names those
  rows, to be corrected first. The same goes for a move whose money has left
  the other booking since.

## Accounts

- **BILL-24** Accounts lists the money work that waits, in the order to do
  it: money to give back, keep or move; final bills to make; balances due,
  the oldest event first; then the payments of the last 7 days, by the day
  they were typed, so a late one is not missed. A payment added there, or money
  given back, kept or moved, leads back to Accounts.
- **BILL-25** All payments shows one month, each day once, with how much came
  each way, for the Accountant's own books. The day is that of the payment, not
  the day it was typed. Money given back stands in it too, and its sums stand
  apart. What was kept or moved is not in it, because no money came or went. It
  can be saved as a file for a spreadsheet, and no cell of that file starts a
  formula, whatever a name holds. A reference of digits alone, like a cheque's
  000123, has a `'` before it there, so the spreadsheet keeps each digit.

## Not built now

- GST bills. The bill's number, date and frozen lines are ready for them.
- One payment typed once for several bookings of a customer.
- A reminder sent by itself. A person always sends it.
