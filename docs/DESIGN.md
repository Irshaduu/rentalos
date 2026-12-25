# Design

How screens look and behave. Read it before any UI work.
What is planned: `docs/PLAN.md`. How the UI lab works: `CONTRIBUTING.md`.
Words on screen: `docs/GLOSSARY.md`.

CSS base: plain CSS with our own tokens, no framework (ADR-0010). The design
system lives in `static/css/`: the tokens, the base, the components, and
the app's frame (`app.css`), with its icons (ADR-0016) and its font
(ADR-0017). Its lab page, `design/lab/system/`, shows every token and
component in every state: check it before building a screen. It started
from the developer's earlier project, whose components were measured for
contrast and tap size, then was recoloured and reshaped to the approved
sample.

---

## Design principles

The client's own rules come first (`docs/MODULES.md`): easy for every user,
and no complications.

- **One main thing per screen.** The most important number is the biggest
  thing on it. On Availability that is what can be promised; on a bill, its
  total.
- **Colour means status, never decoration, and never alone.** Every status
  also has its word, because the Loading Sheet and bills print in black and
  white.
- **Few steps, little typing.** Where work is done standing up, like the
  return check: big photos, big numbers, very little typing.
- **Calm and fast.** Every effect must help the task; if it only decorates,
  it goes. Motion only with a purpose, and none when the device asks for less
  motion.
- **Measured, not guessed.** Each main screen is measured in the browser
  (no overflow, contrast, tap size) before it is called done.

## The look

- **Kasavu:** ink with a gold border, like a kasavu mundu (chosen by the
  client). Two gold lines run across the top of every page.
- **Light and dark** follow the device's own setting; there is no switch in
  the app. Each colour token holds its light and its dark value
  (`light-dark()`), so dark mode needs no second list. A printed page is
  always light.
- **Type:** every word in the device's own font; headings and big numbers
  in Anek Malayalam (ADR-0017). A big number never wraps: it shrinks with
  its tile.
- **Icons** come from one family, Lucide (ADR-0016), and never stand alone:
  a word or a label always says what they mean.
- **The app's mark** is a chafing dish on gold. It stands on the phone's top
  bar, in the browser's tab and on a phone's Home Screen, there with the name
  RentalOS under it. `static/icons/mark.svg` is the drawing, `mark.ico` and
  `mark-180.png` are pictures of it. A change makes all three again.
- **The frame** (`templates/app.html`): on
  a phone, a top bar with the page's name and the round button, and at most
  five tabs at the bottom; from 900 pixels wide, a sidebar with the person on
  top. The round button, or the person in the sidebar, opens Sign out, and for
  the Owner also Users and Business details. A role with more than five
  sections has More as its fifth tab: a short list of the rest, floating above
  the tab bar, opened and closed with no script (`docs/SCREENS.md`).
- **Boxes** open over the screen they come from: from the bottom on a phone,
  at the right side on a laptop. A question is asked in a card in the
  middle, never in the browser's own box.
- **Notices** answer what just happened, at the top of the page, and stay
  until the next page. Nothing disappears by itself before it is read.

## How every screen is built

Home and Stock were designed first, over many rounds, and approved. Every
other screen follows what they share. Check a new screen against this list
before anything else:

1. **The eye only moves down.** One column, no two cards of different things
   side by side. A list uses the full width; one thing (an event, a booking,
   a bill, a form) sits in one centred column, as wide as Home's cards.
2. **A thing is said once.** A day stands once, above or beside its first
   row. The names of columns stand once, in the card's head. Under the
   page's name comes a fact ("18 items, 2,862 pieces"), never a sentence
   about what the page is for.
3. **The whole row or card is the button.** No buttons inside a row. A tap
   opens a box, or the page of a big thing.
4. **A box is its card opened up,** in the same order, over the page it came
   from.
5. **A problem comes first, in red, with its way out.** Red is only for a
   real problem: late, short, missing. What goes to plan is plain.
6. **Each role sees its own next step, and only that one,** at its place in
   the work, when it is due.
7. **Numbers add up, and each can be explained:** who, when and why, one tap
   away.
8. **No example text in a box, no legend, no help sentence** that repeats a
   title.
9. **A photo is a small square in a list,** and big only when its item is
   open. With no photo, the category's sign on a soft square.
10. **The calendar never moves or changes its size:** full width, the first
    thing on Home and on Availability, at the same place.
11. **Money shows only where it is the point,** and only to a role that sees
    it.
12. **Typing is the last choice:** a tap on a usual answer first, then a
    number with big buttons, then a text box.

## The screens

The decisions behind each screen. Its look is its template; what it may do is
in its rules (`docs/rules/`).

- **Home** (approved): the calendar, then the booked events from today on,
  one card per row in the centred column. On a card: who, the event, the
  place, the trip of the pieces as one line (loading, event, back), the
  pieces and the site manager, and at most one hand-over in and one out. A load
  that nobody marked Out says so in red at its loading. The gold marks of the trip
  have a thin darker edge, so they show on white. Why it looks like this:
  `docs/design/home.md`.
- **Details box** (approved): the card's order, a problem first, the place
  with Map and Share, the trip with its times and the next step at its stop,
  the hand-overs, the load behind one tap, and Open the booking. A map link that is
  missing is added from here, and the box comes back after it.
- **The box of a day** (approved): the date, then each event or load as a row that
  opens its booking, and the way to what is free on that day.
- **Stock** (approved): one card for each category; the rent, the purchase
  price and the pieces in straight columns on a wide screen, under the name
  on a phone. The search finds as a person types, and marks the typed words.
  A new item opens the list at its row, and that it was saved is said right over
  it. Why it looks like this: `docs/design/stock.md`.
- **Item box** (approved): the photo, the rent, where the pieces are (the
  lines add up), who has them, the next three weeks, every count change, then
  every price change and every old name, when there is one. A long list shows its
  newest four, and the rest behind one tap.
- **Add an item, Change the count** (approved): the photo first, which shows at
  once in its small square. The usual answer is picked already. While a name is typed, items of nearly the same name show. While a
  count is typed, the pieces after saving show, and in red a booking it would
  leave short.
- **Availability:** Home's calendar at Home's place, where a tap picks the
  day; then what is short on it, in red, what only waits for a load due back
  earlier today, in plain words, and Stock's cards, with owned, booked,
  out and available in straight columns. The big number is what can be promised.
  The search stays while a day is picked, also words typed a moment before, and
  the day while a person types. Why it looks like this:
  `docs/design/availability.md`.
- **Bookings:** the calls due first, then one card per month in Stock's
  shape, the day once. The same search and chips as Stock. The nearest event
  stands first; what is over, the newest first, with a button for the older ones,
  as on Home. Estimates whose date has passed
  stand after the others, in a card of their own month. Why it looks like this:
  `docs/design/bookings.md`.
- **A booking:** one column. Who and when; a problem; the steps from
  Estimate to Paid, in the gold marks of the trip, with this
  role's next step at its place; the event; its hand-overs; the pieces; the money;
  what was changed, behind one tap. The money adds up downwards, from the rent to what is
  still to pay, and a tap on a payment corrects it (`docs/design/payments.md`).
  Cancel stands last, as plain red words. When pieces
  are short, Make it a booking is closed, and the red box above names each item,
  how many are owned, and who has how many of them.
- **Customers:** one card in Stock's shape, by name, with the place under it
  and a letter where an item has its photo. A tap opens the customer's page,
  with Call and Edit. In their box, a phone number that somebody has already
  names them, with the way to them. Their page has their bookings in the same
  cards, each row named by its event, and last, as plain words, the way to put
  two together. Why it looks like this: `docs/design/customers.md`.
- **New estimate:** one column in the order of a phone call: who, what and
  when and where, the items, and the total always in reach of a thumb. The
  times are one line that opens only to change them. What is not there yet, a
  customer or a venue, is added in its place, so the call goes on, and Enter
  there saves it. After an item is added the keyboard is in its count, and Enter goes back to the search. A slow
  answer never takes the keyboard from somebody who types in the next box by then. A
  quick person can type the count, Enter and the next name before the line is there:
  nothing is lost, and no digit lands on another item. A short line says who holds
  the pieces, borrows them with one tap, and looks again with another. Leaving a half
  typed form asks first. Edit is the same form. Once the booking is Out
  it is shorter: the customer, the days and the venue are plain text, one line at
  the top says so, and each item says how many are Out. Once it is Back the items
  are left out. Why it looks like this:
  `docs/design/estimate.md`.
- **Godown:** a timetable. What is late first, then each day once, its loads
  by the clock. A tap opens the booking, with the godown's next step at its
  place. A page that was left open over the night, this one or Home, loads itself
  again when it comes back to the front, unless somebody taps on it at once. Why it looks like this:
  `docs/design/godown.md`.
- **Mark Out:** one big button when everything loaded. The lines are behind one
  tap, and once they are open their own button is the only one.
- **Return check:** one card for each line of the sheet, with the item's photo
  big, because dishes look alike. The usual line
  takes one tap, All 48 back; only a line that differs opens its two
  numbers. Save stays in reach of a thumb, and opens once every line is
  counted. Until then the bar names the first line that is left, and leads to it.
- **Missing and broken, borrowed items:** two cards on the booking's page, each
  row with the one thing to do about it: Came back, or Given back, and after the
  final bill Found. What was done stands under them, with its undo. The Godown
  page lists them last, for every booking. The Missing & Damage bill is sent from
  the first card's head (`docs/design/damage-bill.md`).
- **Accounts:** the money work that waits, in the order to do it, under one
  fact: how much there is to collect. A day of another year says its year. Money saved from there leads back there. All
  payments is its last card for one month. The box for money that waits shows only
  what the picked choice asks for. Why it looks like this:
  `docs/design/accounts.md`.
- **Final bill:** one column that adds up downwards, the total the biggest
  thing on it. The server adds up while a person types, and touches no box. Make
  the final bill asks first, with every sum. Once made: the balance, the
  payments, and the paper. Cancel stands last, as plain red words. Why it looks
  like this: `docs/design/final-bill.md`.
- **Overview:** what needs the Owner first, the worst first and with what to do
  about it, then the month in money, the items that earn most, and the last
  months as bars. Why it looks like this: `docs/design/overview.md`.
- **Business details:** one column in the order of a paper: the name, the
  address, the phones, the logo, how to pay, then the two lines for the foot.
  Under the title, who saved them last. The logo stands on the white of a
  paper, also in the dark.
- **Sign in:** one box and one button.
- **Papers:** the paper as it prints, under its buttons: Share and Print on a
  phone, Download and Print on a laptop. On a narrow screen the paper keeps its
  size and scrolls inside its own frame. The Loading Sheet has Mark Out beside
  them, as its next step. Why they look like this:
  `docs/design/estimate-paper.md` and `docs/design/loading-sheet.md`.

## Devices and their users

The business uses an iPhone, an Android phone, a tablet and two laptops:
the office laptop, which runs Windows, and the Accountant's own.

| Who | Works on |
|---|---|
| Owner | phone |
| Accountant | own laptop, mostly from home, or phone |
| Office Staff | laptop in the office; phones for the field marketing team |
| Godown Manager | phone or tablet, in a godown with a weak mobile signal |
| Site manager | the printed Loading Sheet only (Release 1) |

- Every screen works at phone, tablet and laptop widths.
- The sales screens work well on a phone (`docs/MODULES.md`, point 5).
- Each part is checked on the client's iPhone, on staging, before it goes
  live: every browser on an iPhone uses Safari's engine, not Chrome's.

**The oldest ones that work** (their engines were tried over a whole booking, ADR-0025):

| Device | Needs | The oldest that can have it |
|---|---|---|
| iPhone, iPad | iOS 15.4 or newer | iPhone 6s, 7 and the first SE; iPad Air 2 |
| Android phone, tablet | Chrome 106 or newer, or Samsung Internet 20 | Android 6 |
| Laptop | Chrome 106 or newer, Edge 106 or Firefox 128 | Windows 7, with its last Chrome, 109 |

- **An older one of these is always light.** Before iOS 17.5, Chrome 123, Samsung
  Internet 27 and Firefox 120, a browser does not know `light-dark()`: it gets the light
  colours, from one list in `static/css/tokens.css`. The rest looks the same. Only with
  iOS 15 some rows are plainer, and a photo is sent whole.
- **One that is too old says so,** and shows nothing else
  (`templates/components/too_old.html`): what it needs, and what to do. It works with no
  script. A page never only looks broken.

## Weak signal

- A save shows that it is working, and the button stays locked until the
  answer comes.
- A double tap or a slow network never saves the same thing twice. The server
  is the guard; the button only shows it is busy.
- With no internet, a save says "Not saved", and nothing is sent again later
  by itself. A form asks the server whether it answers before it sends, so
  what was typed stays on the page. If the signal goes after that, nobody can
  say whether it was saved. The same when the server fails on a save: it may have
  failed just after it.
- Then the notice says that it may be saved already, that what was typed is still
  there, and to tap the same button again: the server never saves it twice. It never
  says to load the page again, because that throws away what was typed. It stays until
  the form is sent again or somebody closes it, also when the page answers something
  else meanwhile.
- The error page has nothing typed on it, so it says to look first if it was saved.
  "Not saved" is only for what never reached the server, or what it refused.
- The answer to a save never takes the place of a box opened since. A closed
  box stays closed, unless its form was refused.
- A row that waits for its box goes pale, when the answer is slow.
- Pages stay light. The first time a phone opens a page it loads at most 130 KB, a
  paper 180 KB. The items' photos come beside that, only those near the screen, and
  no word waits for them: at most 500 KB, on a list of 100 items. Each photo is
  loaded once. CI holds all three (`tests/e2e/test_page_size.py`).

## Printing

- Every paper prints clearly in black and white, in large type, on a plain
  printer. No colour printer is needed.
- A paper on the screen is always light, like the sheet that comes out of the
  printer, also in dark mode.
- A paper has one stylesheet, `static/css/paper.css`, for the screen and for its
  file (ADR-0023). Its sizes are in millimetres and points, and its font is Bill
  Sans. It uses no class of the screens' components, because its file does not
  load them: a test says so.
- What each paper shows: `docs/rules/papers.md`.

## Screen states

Each state is designed once, as a shared component, and every screen uses
it. A screen is not done until it handles every state that can happen on it.

| State | What the person sees |
|---|---|
| Loading | A loading sign. The save button stays locked until the answer comes. |
| Slow network | The same as loading. The server never saves the same thing twice. |
| Empty | That there is nothing here yet, and the next step (for example, add the first item). |
| No search results | That nothing matched the search, with a way to clear it. |
| Form errors | Each error next to its field, in plain words. What was typed stays. |
| Success | A short confirmation. |
| Server error | That something went wrong, to try again in a minute, and to look first if a save was kept. It never says that nothing was saved (Weak signal). |
| Not found | That the page or record does not exist. |
| Permission denied | That this role cannot open the page. None of its data is shown. |
| Form open too long | That nothing was saved, and to load the page again. A form sent from a page opened before someone signed in again, often on a shared laptop. |
| Request that cannot be read | That nothing was saved, with a way back. |
| Send that is too big | That nothing was saved, and how big a picture may be. A form that a script sends stays as it is, with a notice that says so. |
| Session expired | The full sign-in page, never inside part of a page, saying what was not saved. |
| Offline | That there is no internet. A save says "Not saved", and nothing is sent again later by itself. |

## Numbers and dates

Indian numbers and dates on every screen, from one formats file
(`apps/core/formats/en/formats.py`), read by Django's own filters. The rupee
sign is written in the template, before the number.

| Number | Looks like | In a template | Where |
|---|---|---|---|
| Whole rupees | 45,23,678 | `floatformat:"0g"` | What the stock was bought for, which no other page shows |
| Paise when there are any | 1,200 or 499.50 | `floatformat:"-2g"` | Every other amount on a screen, in a row or as a total, so two pages never show two numbers for one sum |
| Paise always | 17,800.00 | `floatformat:"2g"` | A printed estimate or bill, in a column a customer adds up by eye |
| Pieces | 1,000 | `floatformat:"0g"` | Every count |

- A number with no filter stays plain, so a year is never split. An amount
  or a count always takes one of these styles.
- An empty amount shows nothing, never 0.00 as if it were free.
- A money box holds a plain number with no commas, like 147500 or 1250.50,
  ready to type over. It is a text box with a number keypad
  (`inputmode="decimal"`), never `type="number"`.
- A count of pieces is a whole number, with a number keypad
  (`inputmode="numeric"`).

| Date | Looks like | In a template | Where |
|---|---|---|---|
| Date, the default | 3 Oct 2026 | no filter | Every screen, unless a line below says otherwise |
| Date and time | 3 Oct 2026, 3:05 PM | no filter | The "Printed on" line of the Loading Sheet, payments, in India time |

- A typed date is read day first: 10/11/2026 is 10 November.
- An Indian mobile number looks like 90000 00001, however it was typed. Any
  other Indian number shows with its 0, like 04002000001, and a number of
  another country with its + and its code, like +12025550101.
  How it is kept: `docs/ARCHITECTURE.md`, Shared rules.

## Help notes

A short line that explains how the system works helps once. After that it only
gets in the way, so it goes into a guide (`docs/guides/`) and not on a screen. What
does stand on a screen, in one or two short sentences:

- a warning before an action, and a rule for what to type;
- an error;
- a fact, like a count, or how a figure is worked out.

## Accessibility

The target is WCAG 2.2, level AA.

- Contrast: at least 4.5 to 1 for normal text, 3 to 1 for large text and
  for controls. One exception: the past days on an item's box, and the days of
  another month on the calendar, are faded, as approved. They say nothing to act
  on, and a screen reader skips them.
- Touch targets: at least 44 by 44 pixels. This is stricter than AA, which
  asks for 24. One exception: a day of the calendar on a phone under 350 pixels
  wide, where seven of 44 have no room beside each other. It is about 40 wide
  there, and still 44 high.
- Labels: every field has a visible label. A screen reader hears a label on
  every box.
- Focus: a box that gets the keyboard focus is never hidden under a pinned
  bar, also in a window at 400% zoom. In a window that low the action bar is not
  pinned: it stands at the end of its form.
- A box that takes the place of another has the keyboard on its title, so a screen
  reader reads out that it changed.
- The names of columns are for the eye. A figure in a column has its word for a
  screen reader, and a day of a calendar its weekday.
- Windows' high contrast takes every background and shadow away. What is picked, and
  what is done or now, has the system's own colours there.
- More space between lines, words and letters (WCAG 1.4.12) cuts nothing off.
- Reflow: no sideways page scroll at 320 pixels wide. A wide table scrolls
  inside its own box.
- Checked: every built page at 320, 375, 768, 900 and 1280 pixels wide, light
  and dark, by a test (`tests/e2e/test_every_page.py`), and by hand with the
  keyboard. The long forms at 400% zoom, high contrast and more space have tests of
  their own (`tests/e2e/test_everyone_can_use_it.py`). A lab page is measured by hand.
