// Tests for tests/e2e/accessibility.js, with Node's own test runner (ADR-0018):
//
//     node --test "tests/js/*.test.js"
//
// They test the sums. That a wrong page is caught is tested in a browser
// (tests/e2e/test_every_page.py).

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  LARGE_TEXT,
  NORMAL_TEXT,
  REACH,
  breaks,
  contrastNeeded,
  flatten,
  over,
  ratio,
  reachOf,
} from "../e2e/accessibility.js";

const BLACK = [0, 0, 0, 1];
const WHITE = [255, 255, 255, 1];

test("the contrast goes from 1, for one colour, to 21, for black on white", () => {
  assert.equal(ratio(WHITE, WHITE), 1);
  assert.equal(ratio(BLACK, WHITE), 21);
  assert.equal(ratio(WHITE, BLACK), 21);
});

test("the lightest grey that WCAG allows on white passes, and one shade lighter fails", () => {
  assert.ok(ratio([118, 118, 118, 1], WHITE) >= NORMAL_TEXT);
  assert.ok(ratio([119, 119, 119, 1], WHITE) < NORMAL_TEXT);
});

test("a colour you can see through mixes with what is under it", () => {
  assert.deepEqual(over([0, 0, 0, 0.5], WHITE), [127.5, 127.5, 127.5, 1]);
  assert.deepEqual(over(BLACK, WHITE), BLACK);
});

test("layers are painted from the bottom one up", () => {
  assert.deepEqual(flatten([[0, 0, 0, 0.5], [255, 0, 0, 1]], WHITE), [127.5, 0, 0, 1]);
  assert.deepEqual(flatten([], WHITE), WHITE);
});

test("large text is 24 pixels, or 18.66 when it is bold", () => {
  assert.equal(contrastNeeded(24, 400), LARGE_TEXT);
  assert.equal(contrastNeeded(18.66, 700), LARGE_TEXT);
  assert.equal(contrastNeeded(23.9, 400), NORMAL_TEXT);
  assert.equal(contrastNeeded(18.66, 600), NORMAL_TEXT);
});

test("a tap is 44 pixels: every point is inside that circle, and 43 pixels do not hold them", () => {
  assert.ok(REACH.every(([right, down]) => Math.hypot(right, down) <= 22));
  const past = 43 / 2;
  assert.ok(REACH.some(([right]) => right > past));
  assert.ok(REACH.some(([right]) => right < -past));
  assert.ok(REACH.some(([, down]) => down > past));
  assert.ok(REACH.some(([, down]) => down < -past));
});

test("a day of the calendar may be narrower only on a phone with no room for seven", () => {
  const widest = (points) => Math.max(...points.map(([right]) => right));

  assert.equal(reachOf(true, 320).length, REACH.length);
  assert.equal(widest(reachOf(true, 320)), 19);
  assert.deepEqual(reachOf(true, 320).map(([, down]) => down), REACH.map(([, down]) => down));
  assert.equal(reachOf(true, 350), REACH);
  assert.equal(reachOf(false, 320), REACH);
});

test("a text is on two lines when a piece starts below the middle of the first one", () => {
  assert.ok(!breaks([{ top: 100, height: 24 }]));
  // The rupee sign, from another font, sits a little off the digits.
  assert.ok(!breaks([{ top: 101, height: 22 }, { top: 99, height: 26 }]));
  assert.ok(breaks([{ top: 100, height: 24 }, { top: 125, height: 24 }]));
});
