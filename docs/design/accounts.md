# Accounts

![Accounts on a laptop: money to give back, final bills to make, balances due, and the payments of the last 7 days](accounts.png)

Made-up data. What each part may show: Accounts in `docs/rules/bills.md`. The
other decisions: `docs/DESIGN.md`, The screens.

- **The page is a list of work, in the order to do it.** The Accountant opens it at
  home in the morning, starts at the top, and what is done goes off the list.
- **Money to give back stands first,** because it is somebody else's money. It is
  there only when some waits, and says why: the booking was cancelled, or it was
  paid too much.
- **One fact under the name:** how much there is to collect, and from how many
  bookings.
- **A tap opens the box, or the bill, and the money saved there leads back to this
  page.** So five balances are five short rounds, and never a search for the way back.
  A bill that is made from here shows itself first, to send it, and its payment then
  leads back too.
- **The last 7 days go by the day a payment was typed.** One that is typed late says
  its own date, so it is not missed in the books.
- **All payments is the last card again, for one month,** by the day of each payment. The
  month can be saved as a file for a spreadsheet, with what was received and what was
  given back in two columns.

![On a phone: the Money card of a cancelled booking, and the box for its money, once to give it back and once to move it](money-to-give-back.png)

- **What happens to a customer's money is never picked for anybody.** It is a choice each
  time. The rest opens with the usual answer: all that waits, UPI, today, and the other
  booking when the customer has only one that takes money.
- **Each choice asks only for what it needs:** how and when for money that is given back,
  the booking for money that is moved, and nothing more for money that is kept.
- **Keep it shows only on a cancelled booking.** An estimate whose date has passed can still
  get a later day, so its box says to cancel it first, and leads to its page.
- **The booking's own money still adds up downwards.** What was given back, kept or moved
  is a line of it, and a tap on that line corrects it.
