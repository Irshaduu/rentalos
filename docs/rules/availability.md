# Rules: availability

The client's first rule (`docs/MODULES.md`): availability is always right.
How many pieces of an item can be promised over a stretch of time. Built in
stage 2 (`docs/PLAN.md`). Why by time: ADR-0013. Where it is read from:
ADR-0021. Look: `docs/DESIGN.md`, Availability.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.

## What is available

- **AVAIL-1** The pieces available over a stretch of time are the pieces
  owned, less the most that are held at any one moment in it.
- **AVAIL-2** A booking that is Booked or Out holds its pieces from its
  loading time until just before its expected back time. So a load back at
  11:00 and another leaving at 11:00 share the same pieces.
- **AVAIL-3** An estimate holds nothing. A cancelled, Back or Billed
  booking holds nothing either.
- **AVAIL-4** A booking whose expected back time has passed, and whose
  pieces are not counted, still holds them: until the end of that day, and
  from the next day on with no end. So a load that is only being unloaded
  never turns a booking weeks away red, and one that is really late never
  frees a piece. That is so for a booking that is Out, and for one that
  nobody marked Out.
- **AVAIL-5** A booking that is Out holds its pieces from the moment it left,
  even when it left before its loading time.
- **AVAIL-6** Missing and broken pieces are held with no end, until they are
  recovered or charged.
- **AVAIL-7** Nothing about availability is stored. It is worked out from
  the bookings and the missing pieces each time it is read, so it can never
  disagree with them.

## What a day shows

- **AVAIL-8** A day shows its lowest count, so it never looks freer than its
  busiest moment. Today counts from now on.
- **AVAIL-9** The parts always add up: owned, less booked, less out, less
  missing or broken, gives available. Below 0, it shows 0 available and how
  many are short. On a booking that is Out, only the pieces that left count as
  out; what waits for a second trip counts as booked.
- **AVAIL-10** Few left is under a fifth of the pieces owned; none left is
  0. Only these two have a colour, and both say it in words too.
- **AVAIL-11** Past days cannot be picked: availability is about what can
  still be promised. The last day is two years ahead. When the address of a
  page names a day outside these, the page shows the nearest one.

## What a booking may take

- **AVAIL-12** A booking never competes with itself: its own pieces are left
  out when its trip is checked. A trip is checked from now on, never over
  time that has passed.
- **AVAIL-13** Making a booking is refused when any item is short over its
  trip. The page names each item, how many are short, how many are owned, and
  which bookings have them, each with how many pieces are Out, booked, missing
  or broken. There is no "book anyway". When a late load holds them, it is
  named first, with a way to give it a new expected back time (AVAIL-15)
  and check again.
- **AVAIL-14** A saved booking is checked again only when it asks for more:
  more pieces of an item, an earlier loading, or a later time back. So a
  booking that became short through someone else can still have its site
  manager changed, or its pieces lowered. More pieces look only at their own
  items; more time looks at every item. When the time back has passed already, it
  first needs a new one. A new time back is never one that has passed: it would
  not free the pieces but hold them longer (AVAIL-4). When a load came back
  early, the return check frees them.
- **AVAIL-15** A new expected back time on a load that is Out is a fact, not
  a wish: it is never refused. The page then names the bookings it leaves
  short, but not one that was just as short before. Putting a booking back to
  Booked (GODOWN-9), and typing what was really loaded (GODOWN-7), are facts
  too.
- **AVAIL-16** Two saves at the same moment never take the same pieces:
  both lock the items they need, in one order, before they look. The second
  one sees what the first one took.
- **AVAIL-17** A shortage can still come later, when a load is late or
  pieces are taken out of the stock. It never changes a booking by itself.
  It shows in red on that booking, on its event card, on Availability and
  on the Owner's Overview. Every page counts it in the same way, over the
  booking's own trip, as when it is booked (AVAIL-12). What only waits for a
  load due back earlier today is not red (AVAIL-19).

## Hand-overs

- **AVAIL-18** A hand-over is worked out, never typed: a booking waits for
  pieces that come back from another one before its loading. It shows only
  when that return is at most 2 days before the loading.
  Pieces that go to a second trip say so in place of a loading time, because
  it has none (GODOWN-11).
- **AVAIL-19** A shortage says where its pieces are. The ones a late load
  holds show in red as waited for, with that load and how many days late it
  is. The ones held by a load that was due back earlier today, and is not
  counted yet, show as a plain hand-over, with that load, and only once: with
  the number that is short. The rest is short even when everything comes back,
  and shows in red with how many. Availability and the item's box say of an item on
  that day how many pieces it waits for in this way, in plain words, and only the
  others are red there.
- **AVAIL-20** Once the first booking is counted, the hand-over is gone:
  its pieces are simply in the godown.

## Not built now

- Extra time before pieces can go out again, like washing for cloths
  (`docs/MODULES.md`, point 13). The office sets a later time back on the
  booking. If the client asks, each category gets its own hours.
