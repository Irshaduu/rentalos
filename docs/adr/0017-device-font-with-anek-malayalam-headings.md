# 0017: Fonts: the device's own font, and Anek Malayalam for headings

**Status:** Accepted (2026-11-28)

## Context

- ADR-0010: fonts are kept in the repo, never loaded from another site,
  and the font must also show Malayalam (ADR-0009).
- The approved sample used two fonts from Google Fonts: Inter for every
  word, and Anek Malayalam (a font family made in Kerala) for headings and
  big numbers. The client approved the Kasavu look with them.
- Signal is weak at the godown, so every file a page waits for costs time.
- Each device has a good font of its own (San Francisco on an iPhone,
  Roboto on Android, Segoe UI on Windows), each with a Malayalam font
  beside it. Inter looks much like them; Anek Malayalam does not, and gives
  the headings their character.
- Measured on 2026-11-28, Google Fonts' files of Anek Malayalam (weights
  500 to 700): 39,516 bytes for English letters; 66,448 bytes for
  Malayalam; 2,896 bytes for other Latin letters. In the browser, that last
  file has no rupee sign: the sign came from the next font in the list.
- Licence: SIL Open Font Licence 1.1, with no reserved font name, so the
  smaller files Google Fonts makes may keep the font's name.

## Decision

- **Every word in the device's own font** (`system-ui`). No file, and every
  device shows Malayalam.
- **Headings and big numbers in Anek Malayalam,** as in the approved sample,
  through the token `--font-display`. One file: Google Fonts' English
  letters, in `static/fonts/anek-malayalam/`, with its licence beside it.
  Every other letter, the rupee sign too, comes from the device's font.
- **The file is checked:** a test holds its SHA-256, like every file from
  outside (`tests/test_safe_defaults.py`).
- **`font-display: optional`:** on a slow first visit a heading shows in the
  device's font and never jumps when the file arrives. The browser keeps
  the file, so the next page has it. Every page asks for the file early
  (`preload`).
- The Malayalam file (66,448 bytes) waits until Malayalam is wanted
  (ADR-0009).
- **Any other font needs its own ADR.**

## Consequences

- A first visit loads one file of 39,516 bytes; every later page has it.
- Body text differs a little from the sample's Inter on Android and
  Windows; the colours, sizes and layout stay as approved.
- In a heading, the rupee sign is drawn by the device's font beside Anek
  Malayalam's digits.
- The font does not update itself: it is checked again with the monthly
  dependency updates.
