// Tests for static/js/paper.js, with Node's own test runner (ADR-0018). The sharing itself is tried in
// a browser (tests/e2e/test_papers.py).

import assert from "node:assert/strict";
import { test } from "node:test";

import { KEPT_FOR, nameOf, sharesFiles, stillGood, waysOut } from "../../static/js/paper.js";

function shown(device) {
  const ways = waysOut({ shares: true, touch: true, alone: false, ...device });
  return Object.keys(ways).filter((way) => ways[way]);
}

test("PAPER-6: a phone shares the file, and opens it to print", () => {
  assert.deepEqual(shown({}), ["share", "print"]);
});

test("PAPER-6: a laptop downloads or opens the file, also when it could share", () => {
  assert.deepEqual(shown({ touch: false }), ["download", "print"]);
  assert.deepEqual(shown({ touch: false, shares: false }), ["download", "print"]);
});

test("PAPER-6: a phone that cannot share a file downloads it", () => {
  assert.deepEqual(shown({ shares: false }), ["download", "print"]);
});

test("PAPER-6: on an iPhone's Home Screen nothing opens the file, because no way leads back", () => {
  assert.deepEqual(shown({ alone: true }), ["share"]);
  // Never a page with no button at all.
  assert.deepEqual(shown({ alone: true, shares: false }), ["download", "print"]);
});

test("PAPER-6: the browser is asked about the file itself", () => {
  const file = { name: "a.pdf" };
  const asked = [];
  const phone = { canShare: (what) => asked.push(what) > 0 };

  assert.equal(sharesFiles(phone, file), true);
  assert.deepEqual(asked, [{ files: [file] }]);
  assert.equal(sharesFiles({ canShare: () => false }, file), false);
  // One that shares only words has share() and no canShare().
  assert.equal(sharesFiles({ share() {} }, file), false);
});

test("a file is shared for five minutes, then asked for again", () => {
  const kept = { file: "the paper", at: 1000 };

  assert.equal(stillGood(kept, 1000 + KEPT_FOR - 1), true);
  assert.equal(stillGood(kept, 1000 + KEPT_FOR), false);
  assert.equal(stillGood(null, 1000), false);
});

test("PAPER-7: a shared file has the name the server gives it now", () => {
  const answer = 'inline; filename="Example Events Estimate 0042.pdf"';

  assert.equal(nameOf(answer, "Estimate 0042.pdf"), "Example Events Estimate 0042.pdf");
  assert.equal(nameOf(null, "Estimate 0042.pdf"), "Estimate 0042.pdf");
});
