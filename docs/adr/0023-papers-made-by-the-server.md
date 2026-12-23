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
  same template and stylesheet that show the paper on the screen.
- **A selector works out every figure.** The template only shows them, so the
  screen and the file can never differ.
- **The file is read from our own files only.** The fetcher refuses every
  other address, so a typed name can never make the server open one.
- **The paper has its own font file, kept in the repo,** with the rupee sign,
  because a server may have no font with one. A customer's name in Malayalam
  needs one more font on the server; it is tried on staging.
- **A phone shares the file** through its own share menu; a laptop opens it.
  One small module does both.
- **One PDF at a time in each process.** The drawing library's font set is
  not safe for two at once.
- **The delivery list and the Loading Sheet carry no money,** so they are
  safe in a driver's hands.

## Consequences

- A paper is the same on every phone, laptop and printer.
- The server needs Pango, so it runs from our own Dockerfile (ADR-0026).
- A PDF takes about half a second and some memory. Both are measured on
  staging.
- Its security releases are read with the monthly updates.
