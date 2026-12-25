# Rules: sign-in

The rules of signing in and signing out (`docs/MODULES.md`, Users and
roles). Built in step 1 (`docs/PLAN.md`). Why: ADR-0019. Who may do what:
`docs/rules/roles.md`. Words: `docs/GLOSSARY.md`.

- Each rule has an ID. A test names the ID of the rule it protects.
- An ID never changes. A new rule takes the next free number.
- Most of these rules were built and tested in the developer's earlier
  project, and are checked again here for this client.

## Who signs in, and how

- **SIGN-1** One sign-in page for every role. It names no role and links to
  no other way in.
- **SIGN-2** Nobody in a business has a password, a username or a phone
  number to sign in. An Owner signs in with their own email and a code sent
  to it. Everyone else signs in with a code that an Owner made for them.
- **SIGN-3** Every Owner has an email. A business cannot get an Owner
  without one. No two users share an email, whatever the capitals of its
  letters, and capitals never matter when it is typed.

## An Owner's email code

- **SIGN-4** The email step gives one answer, whatever was typed: "If this
  email belongs to an Owner, a 6-digit code is on its way." It sends a code
  only to an Owner who is not turned off.
- **SIGN-5** The code has 6 digits. It works once, for 10 minutes, and only
  in the browser that asked for it.
- **SIGN-6** The code is in the email's subject line, so the phone's banner
  shows it without opening the mail.
- **SIGN-7** The email names the business, and says: never share this code;
  nobody will ask you for it.
- **SIGN-8** A new code by email ends the one before.
- **SIGN-9** An Owner gets at most one code a minute, 3 an hour and 10 in 24
  hours, counted in the database. The last one is for a stranger who knows the
  email and guesses: each code has 5 tries (SIGN-11), so they get 50 tries a
  day at a code of 1,000,000.
- **SIGN-10** When this browser has asked too often, for any of these three, the
  page says so, and when it can ask again. It counts only this browser, so it
  never tells who has an email here.
- **SIGN-11** Five wrong codes end the code. Each wrong code says how many
  tries are left, and stays in its box, so one wrong digit can be fixed. An
  email with no Owner behind it is answered the same way: the tries and the
  10 minutes that the page speaks of are counted in the browser, for every
  email. So a code that a newer one ended is answered as a wrong one.
- **SIGN-12** If the email cannot be sent, the code is deleted, the page
  says the email did not go out, and the try counts towards no limit.
  When the browser still waits for an earlier code, the page says that this
  one still works.
- **SIGN-13** The code step cannot be opened without the email step.
- **SIGN-14** When no email reaches an Owner, the developer can make a code
  on the server and give it to them by phone. No email has to have gone out
  first. The code is 8 letters, like one from an Owner (SIGN-16), and is
  typed in the same box, on any device. It works once, for 10 minutes. A new
  one ends the one before. It spends no limit of the codes by email, and a
  code by email never ends it, so a stranger who keeps asking for codes
  cannot stop it. It is made only for an Owner who is not turned off.

## A code from an Owner

- **SIGN-15** An Owner makes a code for one person, on that person's row of
  the Users screen (ROLE-41). A code is never made for an Owner.
- **SIGN-16** The code is 8 letters, from 20 letters with no vowels and
  nothing that looks like a digit, shown in two groups of 4, like
  BCDF-GHJK. Capitals, spaces and the dash never matter when it is typed.
- **SIGN-17** It works once, for 10 minutes, on any device. A new code for
  the same person ends the one before.
- **SIGN-18** The code is shown once, when it is made, with a way to copy
  it. It can never be shown again: a lost code is replaced by a new one.
- **SIGN-19** Every code keeps who made it, for whom, when it was made, and
  when it was used.
- **SIGN-20** A code that does not work gets one answer, whatever the
  reason: wrong, used, ended, or for a person who is turned off. So the page
  never tells a stranger who signs in here.
- **SIGN-21** A browser that types 5 wrong codes in 15 minutes is told to
  wait, and when it can try again. Clearing the browser's cookies starts that
  count again, so each internet address has a limit too: 20 tries in a quarter
  of an hour by the clock, where a try is a wrong code of 8 letters or an ask for
  a code by email. It is higher, because an office, or many phones of one
  mobile network, can share an address. What cannot be a code, like 7 letters,
  is a slip and counts nothing. Both only slow guessing: the real guard is the
  code's length (SIGN-16) and its 10 minutes. The limit of an address is on only
  where a setting names the header that the host's own proxy writes. An address
  in any other header counts for nothing, and with no address there is no such limit,
  so a stranger can never keep everybody out.
- **SIGN-22** Two devices that type one code at the same moment meet at a
  lock: only one gets in.

## Every code

- **SIGN-23** A code is kept only as a hash made with the server's secret
  key, never as the code itself.
- **SIGN-24** A button shows it is busy after the first tap, and a second
  tap sends nothing. So a double tap never spends two tries, and never
  sends two emails. When the answer gets lost on a weak signal, the same form
  sent again goes on with the code already sent, and sends no second email.

## Staying signed in

- **SIGN-25** A person stays signed in on a device until 30 days after
  their last visit there. Each visit starts the 30 days again. Closing the
  browser does not sign them out.
- **SIGN-41** What a browser keeps before anybody has signed in there, like
  the email that was typed, is gone a day after the last visit. An ask that has
  to wait keeps nothing new. So what a stranger leaves in the database is gone
  after a day, and it is little once each internet address has its limit
  (SIGN-21). Without that limit, each send of theirs leaves one visit for that
  day.
- **SIGN-26** Someone already signed in who opens the sign-in page goes to
  the start page.
- **SIGN-27** After signing in, a person goes to the page they first asked
  for, if it is on this site; otherwise to the start page. The Sign out page
  is never opened this way.
- **SIGN-28** A visitor who is not signed in, or whose session has ended,
  goes to the sign-in page, and back to the page after signing in. If they
  were saving something, the sign-in page says it was not saved. A file to
  download opens no page, so they go back to the page they tapped Download on.
- **SIGN-29** A request from inside a page whose session has ended sends
  the whole page to the sign-in page, never just a part of it.

## Signing out and turning off

- **SIGN-30** Sign out asks first, and says that a new code is needed to
  sign in again.
- **SIGN-31** There is one Sign out button, and it sends a POST. Opening an
  address never signs anyone out.
- **SIGN-32** After signing out, the sign-in page shows. It shows too, with
  no warning, when someone who is signed out already presses Sign out. A notice
  that nobody has seen yet goes too, so the next person never reads it.
- **SIGN-33** A person who is turned off is signed out on every device at
  their next request, and no code works for them. The codes they made for
  others end too, and they make no new one. A change of the people that was
  on its way when an Owner was turned off is refused, so they never turn
  themselves on again or add themselves as someone new.

## The developer's own sign-in

- **SIGN-34** The developer signs in only at the Django admin's own page,
  with a username and a password, and is never a member of a business. The
  business's sign-in page never takes a password, so a visitor to the admin
  goes to the admin's own page.
- **SIGN-35** Five wrong passwords in a row lock that account for 15
  minutes from the last one. A wrong password more than 15 minutes after the
  one before starts the count again. A locked account is refused even with
  the right password, also when both were sent at the same moment. Otherwise
  the right password clears the count. On the server that page is off, unless
  a setting turns it on for an emergency (ADR-0026).

## The page, and the people

- **SIGN-36** The sign-in page has one box, for a code or an email. What has
  an @ in it is an email and goes on to the emailed code; anything else is a
  code of 8 letters, from an Owner or by phone (SIGN-14). An email that is
  not whole, like one with nothing after the @, is a slip: the page says so,
  and it counts nothing (SIGN-10).
- **SIGN-37** An Owner adds a person with a name and a role. When the role
  is Owner, an email is needed too (SIGN-3).
- **SIGN-38** An Owner cannot turn themselves off, so a business always has
  someone who can let people in. Two Owners who turn each other off at the
  same moment meet at a lock: the second is refused. A person who was
  turned off can be turned on again, and then needs a new code on every
  device.
- **SIGN-39** The Users screen shows when each person was last here, to
  within 5 minutes, and who has not signed in yet.
- **SIGN-40** An Owner can change a person's name at any time, and move them
  between the roles that sign in with a code from an Owner. The new role
  counts from their next page. Nobody becomes an Owner or stops being one
  this way, because an Owner signs in another way: they are added as a new
  user, and the old one is turned off. Only what an Owner changed in the box
  is saved, so two Owners with one person open never undo each other's work.

## Not built now

- A list of each person's signed-in devices, with Remove.
- Giving the Accountant the power to make codes: ROLE-41 moves to that role
  with one line.
- Changing an Owner's email.
- Face ID or a fingerprint (passkeys), with its own ADR, once the web
  address is fixed.
