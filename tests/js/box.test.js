// Tests for static/js/box.js, with Node's own test runner (ADR-0018). The dialog itself is
// checked in a browser.

import assert from "node:assert/strict";
import { test } from "node:test";

import { onTheShade } from "../../static/js/box.js";

const box = { left: 800, right: 1260, top: 0, bottom: 700 };

test("a tap beside the box is on the shade, on every side", () => {
  assert.equal(onTheShade(box, 400, 300), true);
  assert.equal(onTheShade(box, 1270, 300), true);
  assert.equal(onTheShade(box, 900, -1), true);
  assert.equal(onTheShade(box, 900, 701), true);
});

test("a tap in the box, also on its own edge, never closes it", () => {
  assert.equal(onTheShade(box, 900, 300), false);
  assert.equal(onTheShade(box, 800, 0), false);
  assert.equal(onTheShade(box, 1260, 700), false);
});
