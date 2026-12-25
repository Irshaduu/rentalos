# Home

![Home on a laptop: the month calendar, then the coming events, one card for each, with a late load in red](home.png)

Made-up data. What each part may show: Home in `docs/rules/bookings.md`, and
Hand-overs in `docs/rules/availability.md`. The other decisions:
`docs/DESIGN.md`, The screens.

- **The same page for every role, with no money.** The month first, then what
  comes, so everyone who works on an event reads the same facts.
- **The calendar gives the month at a glance.** Darker gold is a busier day. For the
  Godown Manager a day counts loads, because that is their work. A tap opens that
  day, also a past one.
- **A past day is plain, so what is still open on it stands out:** soft red, with a
  truck for a load that is not back yet, or that nobody marked Out. It stands on the
  day the load was due, and goes by itself once the load is counted or marked Out.
- **The day stands once, at the left edge,** and the cards stand in one column under
  the calendar. The eye only moves down.
- **The trip of the pieces is one line:** loading, event, back. Gold is done, gold
  with a ring is now, a gold ring is next. Each has a thin darker edge, so the gold is
  easy to see on white.
- **A card has at most one line of pieces that come and one of pieces that go.** Red is
  only for what is late, or short even when everything comes back.
- **A load that nobody marked Out says so in red, at its loading,** and not only on the
  calendar. Everybody who reads the card knows that the pieces may still be here.
- **No button on a card.** The whole card opens its box.
- **The events come in parts of two weeks,** for a weak signal. A part with nothing in
  it is passed over, so a tap on the button always shows something.

![The box of an event on a phone: a late load first in red, then the place, the trip with the godown's next step, and the load](event-box.png)

- **The box is its card opened up,** in the same order: a problem first, with its way
  out, then the place, the trip with its times, the hand-overs and the load.
- **A map link is added from here once, for every booking at that place.** The event's
  box comes back after it, and the cards under it show the sign.
- **The godown's next step stands at its stop of the trip,** from the day it is due, and
  only for who does it. So the day's work starts from Home, and Mark Out comes back to
  the box, with Home up to date under it.
- **Every item is behind one tap,** in the order of the Loading Sheet, because most
  looks at the box ask only where and when.
