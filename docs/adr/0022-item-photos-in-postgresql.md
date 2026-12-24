# 0022: Item photos: made small on the phone, kept in PostgreSQL

**Status:** Accepted (2026-12-24)

## Context

- Each item may have one photo. It shows as a small square in lists, on the
  return check and on the estimate form, and big when the item is opened
  (`docs/rules/stock.md`, STOCK-17 to STOCK-19).
- A phone photo is 3 to 8 MB. The godown has a weak mobile signal.
- The host wipes its disk at each deploy, and a disk that stays turns off
  deploys without downtime (ADR-0026).
- Three places were compared:
  - **object storage** (like Cloudflare R2): made for files, but one more
    account, key and bill, its own backup, and a photo saved while the
    database save fails is left behind;
  - **a disk on the host:** simple, but see above, and it is outside the
    database's backup;
  - **the database:** nothing new to run, one backup holds everything, and a
    photo is saved with its item or not at all. It makes the database
    bigger.
- The size is small and known: a few hundred items, one photo each, made
  small first. At 150 KB a photo, 500 items take about 75 MB.

## Decision

- **The phone makes the photo smaller before it is sent,** in a small
  JavaScript module: at most 1,600 pixels on its long side.
- **The server never keeps the file it was sent.** Pillow opens it, checks
  that it is a real picture within a size limit, turns it the right way up,
  and makes two new ones: at most 1,200 pixels for the item's box, and 192
  for lists. Everything else in the file, like where it was taken, is gone.
- **It reads only JPEG and PNG,** of at most 10 MB and 16 million pixels. The
  pixels are counted before the picture is unpacked, so a small file cannot
  fill the server's memory. A phone's other kinds become a JPEG on the phone.
- **The server makes a big picture small before any other step, and reads one
  at a time in each process,** because every step makes a copy. The biggest
  allowed file then needs about 100 MB for half a second, and about 165 MB
  when it has clear parts (measured on 2026-12-24). It needed 220 MB before,
  and twice that for two at once.
- **Both are kept in PostgreSQL,** in their own model, `ItemPhoto`, never
  read with the item itself.
- **A signed-in address serves them.** Its key changes with each new photo,
  so the phone may keep a photo for a year, whatever its cookies are. This is the one answer a
  signed-in person gets that the browser may keep: it holds a picture of a
  dish, nothing private.
- **Pillow** is the image library, at an exact version, updated with the
  monthly updates. Its security notes are read each time. Version 13.0.0 has
  one open note (GHSA-rr9w-vmjp-9cg9, in ImageMath, which nothing here uses)
  and no fixed version yet. CI lets this one through until a fix is out, and
  then turns red by itself.

## Consequences

- One backup and one restore cover everything.
- No new account, cost or key.
- The database grows with the photos, and so does each backup. The limits
  above keep that small.
- The server needs about 165 MB of free memory for each of its processes
  (ADR-0026).
- If photos ever become many (several for each item, or many businesses on
  one server), the same model can point to object storage instead. Nothing
  else changes, because every page asks the same address.
