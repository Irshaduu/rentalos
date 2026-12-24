// Tests for static/js/search.js, with Node's own test runner (ADR-0018).

import assert from "node:assert/strict";
import { test } from "node:test";

import { withSearch } from "../../static/js/search.js";

const DAY = "http://127.0.0.1:8000/availability/?day=2026-12-26";

test("a link takes what is typed, and keeps what else it asks for", () => {
  assert.equal(withSearch(DAY, "dish"), `${DAY}&q=dish`);
  assert.equal(withSearch(`${DAY}&q=di&category=1`, "dish"), `${DAY}&q=dish&category=1`);
});

test("a search with a sign or a letter of Malayalam stays the same words", () => {
  const typed = "tray & lid \u0d15";
  assert.equal(new URL(withSearch(DAY, typed)).searchParams.get("q"), typed);
});

test("an emptied box takes the old search away", () => {
  assert.equal(withSearch(`${DAY}&q=dish`, ""), DAY);
  assert.equal(withSearch(`${DAY}&q=dish`, "  "), DAY);
});
