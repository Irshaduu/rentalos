// Tests for static/js/new_day.js, with Node's own test runner (ADR-0018). That the page is loaded
// again is tested in a browser (tests/e2e/test_godown.py).

import assert from "node:assert/strict";
import { test } from "node:test";

import { isAnotherDay } from "../../static/js/new_day.js";

test("a page is of another day after midnight, not after some hours", () => {
  const evening = new Date(2026, 11, 25, 22, 0);
  assert.equal(isAnotherDay(evening, new Date(2026, 11, 25, 23, 59)), false);
  assert.equal(isAnotherDay(evening, new Date(2026, 11, 26, 0, 1)), true);
});

test("the same day of another month is another day", () => {
  assert.equal(isAnotherDay(new Date(2026, 10, 25), new Date(2026, 11, 25)), true);
});
