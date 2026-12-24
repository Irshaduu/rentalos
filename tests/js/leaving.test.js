// Tests for static/js/leaving.js, with Node's own test runner (ADR-0018):
//
//     node --test "tests/js/*.test.js"
//
// They test which taps leave the page. The question itself is tested in a browser
// (tests/e2e/test_estimate_form.py).

import assert from "node:assert/strict";
import { test } from "node:test";

import { isWorthKeeping, leavesThePage, opensBeside } from "../../static/js/leaving.js";

const HERE = "https://rental.example/bookings/new/1/?day=2026-12-20";

function link(href, { target = "", download = false } = {}) {
  return {
    href: new URL(href, HERE).href,
    target,
    hasAttribute: (name) => name === "download" && download,
  };
}

test("a link to another page leaves this one", () => {
  assert.equal(leavesThePage(link("/stock/"), HERE), true);
  assert.equal(leavesThePage(link("/stock/#first", { target: "_self" }), HERE), true);
  // The page itself, opened again, forgets what was typed too.
  assert.equal(leavesThePage(link(HERE), HERE), true);
});

test("a link to a place on this page stays", () => {
  assert.equal(leavesThePage(link("#main"), HERE), false);
  assert.equal(leavesThePage(link("#main"), `${HERE}#estimate`), false);
});

test("a new tab, a file and a call open beside this page", () => {
  assert.equal(leavesThePage(link("/bookings/2/", { target: "_blank" }), HERE), false);
  assert.equal(leavesThePage(link("/paper/", { download: true }), HERE), false);
  assert.equal(leavesThePage(link("tel:9000000001"), HERE), false);
});

test("a click with a key held down opens a tab or a window of its own", () => {
  const click = { ctrlKey: false, metaKey: false, shiftKey: false, altKey: false };

  assert.equal(opensBeside(click), false);
  for (const key of Object.keys(click)) {
    assert.equal(opensBeside({ ...click, [key]: true }), true);
  }
});

test("a search holds nothing to lose", () => {
  assert.equal(isWorthKeeping({ type: "search" }), false);
  assert.equal(isWorthKeeping({ type: "text" }), true);
});
