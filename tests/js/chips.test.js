// Tests for static/js/chips.js, with Node's own test runner (ADR-0018).

import assert from "node:assert/strict";
import { test } from "node:test";

import { scrollToShow } from "../../static/js/chips.js";

test("a chip already in view moves nothing", () => {
  assert.equal(scrollToShow(100, 80, 0, 340), 0);
  assert.equal(scrollToShow(100, 80, 60, 340), 60);
});

test("a chip past the end comes in, by as little as it takes", () => {
  assert.equal(scrollToShow(400, 90, 0, 340), 150);
});

test("a chip before the start comes in from its start", () => {
  assert.equal(scrollToShow(0, 90, 150, 340), 0);
});

test("a chip wider than the row shows from its start", () => {
  assert.equal(scrollToShow(200, 400, 0, 340), 200);
});
