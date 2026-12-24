// Tests for static/js/share.js, with Node's own test runner (ADR-0018).

import assert from "node:assert/strict";
import { test } from "node:test";

import { waysOut } from "../../static/js/share.js";

test("SIGN-18: a phone can send the code and copy it", () => {
  const phone = { share() {}, clipboard: { writeText() {} } };

  assert.deepEqual(waysOut(phone), { share: true, copy: true, either: true });
});

test("a laptop with no share list can still copy", () => {
  const laptop = { clipboard: { writeText() {} } };

  assert.deepEqual(waysOut(laptop), { share: false, copy: true, either: true });
});

test("a page with no https can do neither, so no button promises it", () => {
  assert.deepEqual(waysOut({}), { share: false, copy: false, either: false });
});
