# Bookings

![The Bookings list on a laptop: the calls that are due, then one card for each month](bookings.png)

Made-up data. What each part may show: `docs/rules/bookings.md`. The other
decisions: `docs/DESIGN.md`, The screens.

- **The calls that are due stand first,** because they are today's work. Each says
  what the customer said the last time, and how late the call is.
- **One card for each month, and the day once,** like a wall calendar read from top
  to bottom. The nearest event is the next one to work on, so it stands first.
- **The status is a word with its colour.** Only what is really late is red: a load
  that is not back, or one that nobody marked Out.
- **One search for a number, a customer, an event, a place or a phone number.** The
  chips count what the search finds, so a booking that is over is never lost.

![The page of an estimate: a late load in red, then the steps from Estimate to Paid](booking.png)

- **A problem comes first, with its way out.** Pieces that are short name their
  bookings, and a late load has a button to its own page.
- **Make it a booking stands at its step,** and is closed while something stands in
  the way, with the reason beside it. The server looks again under a lock when it is
  tapped, so nobody books pieces that somebody else took a moment before.
- **The Godown Manager gets the same page with no money on it,** and no word about
  money either: the steps end at Back, and a cancelled one does not say why.
