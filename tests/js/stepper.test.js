// Tests for static/js/stepper.js, with Node's own test runner (ADR-0018).

import assert from "node:assert/strict";
import { test } from "node:test";

import { stepped } from "../../static/js/stepper.js";

test("one more and one less change the number by one", () => {
  assert.equal(stepped("48", 1), "49");
  assert.equal(stepped(" 48 ", -1), "47");
});

test("an empty box starts at 1, and comes back to empty, never below", () => {
  assert.equal(stepped("", 1), "1");
  assert.equal(stepped("1", -1), "");
  assert.equal(stepped("", -1), "");
});

test("a box where 0 is an answer goes down to a 0 that shows", () => {
  assert.equal(stepped("1", -1, true), "0");
  assert.equal(stepped("0", -1, true), "0");
  assert.equal(stepped("", -1, true), "0");
  assert.equal(stepped("0", 1, true), "1");
});

test("one less stops at what has left already", () => {
  assert.equal(stepped("5", -1, false, 4), "4");
  assert.equal(stepped("4", -1, false, 4), "4");
  assert.equal(stepped("", 1, false, 4), "4");
  assert.equal(stepped("4", 1, false, 4), "5");
});

test("what is not a number counts as none", () => {
  assert.equal(stepped("4O", 1), "1");
  assert.equal(stepped("-5", 1), "1");
});

test("the number never goes past the most a box takes", () => {
  assert.equal(stepped("99999", 1), "99999");
});
