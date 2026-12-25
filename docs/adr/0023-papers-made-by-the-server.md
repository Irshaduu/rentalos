# 0023: Papers: one sheet for the screen and its PDF, made by the server

**Status:** Proposed (2026-12-23). Accepted when it is built, and a paper is
printed on the client's printer and shared from the client's iPhone.

## Context

- Five papers leave the system (`docs/rules/papers.md`): the estimate, the
  Loading Sheet, the delivery list, the Missing & Damage bill, and the
  final bill.
- Customers get them on WhatsApp, as a file. The godown prints the Loading
  Sheet on a plain printer.
- The developer's earlier project measured the browser's own Print on an
  iPhone: about 6.7% bigger than asked, other margins, and Safari's own line
  at the foot. A paper that differs on each device is not a bill.
- That project makes its papers with WeasyPrint, from the same HTML the
  screen shows. It is built and tested on Django 6.1, on Windows and in CI.
- WeasyPrint draws text with Pango, a system library: from MSYS2 on the
  Windows laptop, from the system's packages in CI and on the server.

## Decision

- **WeasyPrint makes every PDF on the server,** at an exact version, from the
  same template and stylesheet that show the paper on the screen
  (`apps/core/pdf.py`, `static/css/paper.css`). The paper has the size of a
  printed page on the screen too, so it breaks its lines at the same places. On
  a phone it scrolls inside its own frame.
- **A selector works out every figure.** The template only shows them, so the
  screen and the file can never differ.
- **The file is read from our own files only:** our stylesheets and fonts from
  the disk, and what the page hands over, like the logo, from the database. The
  fetcher refuses every other address, and then the PDF is not made. So a typed
  name can never make the server open one.
- **The paper has its own font file, kept in the repo,** with the rupee sign,
  because a server may have no font with one. It is Bill Sans: the regular and
  the bold of Carlito 1.104, cut down and renamed by the developer's earlier
  project, as its licence asks (SIL Open Font Licence 1.1, beside the files). A
  test holds the SHA-256 of both.
- **A name in Malayalam takes its letters from Noto,** which the server's image
  has from Debian's package `fonts-noto-core`, with the letters of most other
  scripts too. CI makes a paper with such a name in the image, and looks for the
  font inside the file.
- **A phone shares the file** through its own share menu; a laptop downloads it,
  because WhatsApp stands in a browser's tab there, where no share menu reaches.
  Both can open it to print. One small module shows the right buttons
  (`static/js/paper.js`), and with no script Download and Print still work.
- **Every page says at its foot which paper it is and its number,** like 2 / 3,
  also a paper of one page: 1 / 1 says that no page is missing.
- **A paper asks for no font feature,** like figures of one width: the font has them
  already. With one, WeasyPrint 70.0 keeps some memory of every paper for good. A site
  with the memory of the smallest plan was stopped for it, some time after 1,500 papers
  (tried in CI on 2026-12-25). A test reads `paper.css` for it, and CI makes many
  papers and looks at the memory (`tests/image/try_image.py`).
- **One PDF at a time in each process.** The drawing library's font set is
  not safe for two at once.
- **The delivery list and the Loading Sheet carry no money,** so they are
  safe in a driver's hands.

## Consequences

- A paper is the same on every phone, laptop and printer.
- The server needs Pango, so it runs from our own Dockerfile (ADR-0026).
- On the developer's laptop a short paper took about 0.1 seconds, and the first
  one after a start 3 to 19 seconds, because the drawing library and the fonts
  are loaded then (measured on 2026-12-24). The time on the server is measured on
  staging. Its memory is held in CI (ADR-0026).
- Its security releases are read with the monthly updates.
