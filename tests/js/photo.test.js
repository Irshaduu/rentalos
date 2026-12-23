// Tests for static/js/photo.js, with Node's own test runner (ADR-0018). What needs a real photo and
// a real file box is in tests/e2e/test_stock.py.

import assert from "node:assert/strict";
import { test } from "node:test";

import { comesBack, fitted, LONGEST } from "../../static/js/photo.js";

test("STOCK-17: a phone photo is made smaller, in its own shape", () => {
  assert.deepEqual(fitted(4032, 3024, LONGEST), [1600, 1200]);
  assert.deepEqual(fitted(3024, 4032, LONGEST), [1200, 1600]);
});

test("a small photo never grows, and a very thin one keeps a side", () => {
  assert.deepEqual(fitted(640, 480, LONGEST), [640, 480]);
  assert.deepEqual(fitted(8000, 2, LONGEST), [1600, 1]);
});

test("a refused form gets its photo back, and the form of the next item starts empty", () => {
  const before = { address: "/stock/new/1/" };

  assert.equal(comesBack(before, "/stock/new/1/"), true);
  assert.equal(comesBack(before, "/stock/new/2/"), false);
  assert.equal(comesBack(null, "/stock/new/1/"), false);
});
