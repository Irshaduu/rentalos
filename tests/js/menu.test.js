// Tests for static/js/menu.js, with Node's own test runner (ADR-0018).

import assert from "node:assert/strict";
import { test } from "node:test";

import { leftBehind } from "../../static/js/menu.js";

const menuWith = (...inside) => ({ contains: (element) => inside.includes(element) });

test("a tap outside an open menu closes it", () => {
  const more = menuWith("a row of More");

  assert.deepEqual(leftBehind([more], "the page"), [more]);
});

test("a tap inside a menu keeps it open, and closes the other one", () => {
  const more = menuWith("a row of More");
  const account = menuWith("Sign out");

  assert.deepEqual(leftBehind([more, account], "a row of More"), [account]);
});
