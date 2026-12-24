# 0029: CI runs the tests side by side, with pytest-xdist

**Status:** Accepted (2026-12-24)

## Context

- Every change waits for its checks. The browser tests are the slowest: two
  of their three parts took almost 6 minutes, and they grow with every page.
- The tests ran one after another, on a GitHub machine with 4 cores.
- More jobs would be more machines, and each one needs a minute to get ready.

## Decision

- **pytest-xdist** shares a job's tests over workers that run at once, one for
  each core (`-n auto`). Each worker has a test database of its own, and in
  the browser tests a site and a browser of its own. A worker that is done
  takes tests from one that is not (`--dist worksteal`).
- **Safari's part runs 2 at once.** Its engine needs more of the machine: 4 at
  once were not faster, and now and then a page never said it was loaded.
- **Only CI asks for it.** A plain `uv run pytest` still runs one test after
  another, which is right for a laptop with 2 cores and for finding an error.
- It is a development-only package, like the others of ADR-0005.

## Consequences

- Measured on 2026-12-24, over 4 runs, the tests alone: the normal ones took
  210 seconds before and about 120 now, every page 333 and about 150, Chrome's
  176 and about 100, Safari's 352 and about 210.
- One test can never be faster than itself. The longest one, the Owner's walk
  through every page, sets the time of its part. When it gets too long, it is
  split.
- No test may lean on another one, or on a file or a port they share. One that
  passes alone and fails beside others is wrong: fix the test.
