# Availability

![Availability on a laptop: the month calendar, the picked day with what is short in red, then the items](availability.png)

Made-up data. What each part may show: `docs/rules/availability.md`, and
HOME-3 and HOME-7 in `docs/rules/bookings.md`. The other decisions:
`docs/DESIGN.md`, The screens.

- **The calendar picks the day.** On the phone a customer says a date first. A
  darker day has more events, so a busy week is seen before anything is asked.
  A past day has no link: only what can still be promised is asked for.
- **The day stands once,** between the calendar and what it shows. Looking at
  another month does not change it.
- **Estimate for this day opens the form with the day filled in,** for the roles that
  make one. The question on the phone is most often the start of an estimate.
- **What is short comes before the search,** and stays whatever is searched. It
  is the one thing on the page that must be put right.
- **Pieces that were due back earlier today are no alarm.** On a day with a hand-over
  they are late for the page from the time back until the godown counts them, so it
  says in plain words what waits for them. Red that comes on every such day would teach
  the team to look past it.
- **Owned, less booked, less out, less missing or broken, gives available.** The
  row adds up, so nobody has to trust the big number. It counts the day's busiest
  moment, so it never looks freer than it is.
- **Only few left and none left have a colour,** each with its word, also on a wide
  screen.
- **A tap opens the item's box on that day,** with who has the pieces. Each of them
  leads to its booking.
