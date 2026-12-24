// Tests for apps/godown/static/godown/return_check.js, with Node's own test runner (ADR-0018).

import assert from "node:assert/strict";
import { test } from "node:test";

import { isCounted, missingOf } from "../../apps/godown/static/godown/return_check.js";

test("a line that is all back is counted with one tap", () => {
  assert.equal(isCounted("all", "", ""), true);
  assert.equal(isCounted("", "", ""), false);
});

test("a line that differs is counted when both its numbers are typed, a 0 too", () => {
  assert.equal(isCounted("differs", "6", "0"), true);
  assert.equal(isCounted("differs", "0", "0"), true);
  assert.equal(isCounted("differs", "6", ""), false);
  assert.equal(isCounted("differs", " ", "1"), false);
});

test("a number that cannot be right counts too, so the server says why", () => {
  assert.equal(isCounted("differs", "6.5", "99"), true);
});

test("what did not come back is missing", () => {
  assert.equal(missingOf(8, "6"), 2);
  assert.equal(missingOf(8, "0"), 8);
  assert.equal(missingOf(8, "8"), 0);
});

test("nothing is said to be missing while nobody can say", () => {
  assert.equal(missingOf(8, ""), 0);
  assert.equal(missingOf(8, "6.5"), 0);
  // More than went out: the server refuses it.
  assert.equal(missingOf(8, "9"), 0);
});
