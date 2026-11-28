# 0016: Icons: Lucide, only the icons we use, kept in the repo

**Status:** Accepted (2026-11-28)

## Context

- Every screen needs icons: the menu, buttons, notices, the state pages.
  They must look like one family, so the system looks like one product.
- ADR-0010: no build step, and fonts and icons are kept in the repo, never
  loaded from another site. The strict CSP allows files from our own site
  only.
- The approved sample (the private lab) was drawn with Lucide 1.59.0. The
  developer's earlier project chose Lucide after comparing it with Tabler,
  Heroicons and Bootstrap Icons, and checked the 1.59.0 release file
  (GitHub release zip, SHA-256 `aae4638a...e176a`). Its copy matched that
  checksum again on 2026-11-28.
- An icon font downloads the whole font, shows an empty box if the font
  fails, and a screen reader may read an odd character. An SVG does none of
  that.
- The sample's mark, a chafing dish on gold, is our own drawing in Lucide's
  style. Later, each item category gets a sign of its own the same way.

## Decision

- **Lucide, pinned to one release** (1.59.0 now; licence: ISC, and MIT for
  the icons that came from Feather).
- **Only the icons we use,** copied into one file, `static/icons/icons.svg`
  (an SVG sprite), with the release and its checksum noted at the top.
  Lucide's licence sits beside it, in `static/icons/LICENSE`.
- **Our own drawings** sit in the same file, marked as ours, in Lucide's
  style: a 24 by 24 grid, round line ends.
- **One template tag writes the markup:** `{% icon "house" %}`, from
  `apps/core/templatetags/icons.py`. A test checks that every icon a
  template or the lab asks for is in the file.
- **An icon takes the colour and size of the text beside it;** tokens set
  its line width and the sizes of the menu and the tabs.
- **An icon never carries meaning alone:** a visible word sits next to it,
  or its button has a label for screen readers. The icon itself is hidden
  from screen readers.
- **Any other icon set needs its own ADR.**

## Consequences

- One small file holds every icon, kept by the browser once, with no font
  and nothing from another site.
- Adding an icon is a small step by hand: copy its shapes from the pinned
  release into the file. For the few dozen icons a rental business needs,
  a script is not worth it.
- The icons do not update themselves. The release is updated by hand with
  the monthly dependency updates (`docs/PLAN.md`).
