// Tests for static/js/draft.js, with Node's own test runner (ADR-0018). That a browser keeps a draft
// is in tests/e2e/test_return_check.py.

import assert from "node:assert/strict";
import { test } from "node:test";

import { fillIn, readDraft, typedIn } from "../../static/js/draft.js";

const line = (way) => [
  { name: "way", type: "radio", value: "all", checked: way === "all" },
  { name: "way", type: "radio", value: "differs", checked: way === "differs" },
];

test("only what a person typed or picked is kept", () => {
  const boxes = [
    { name: "token", type: "hidden", value: "secret" },
    { name: "", type: "submit", value: "Save" },
    { name: "back", type: "text", value: "6" },
    { name: "broken", type: "text", value: "" },
    ...line("differs"),
  ];

  assert.deepEqual(typedIn(boxes), { back: "6", way: "differs" });
  assert.deepEqual(typedIn(line("")), {});
});

test("a typed 0 is an answer, so it is kept", () => {
  assert.deepEqual(typedIn([{ name: "broken", type: "text", value: "0" }]), { broken: "0" });
});

test("a draft is read only for what it is about", () => {
  const text = JSON.stringify({ of: "first", typed: { back: "6" } });

  assert.deepEqual(readDraft(text, "first"), { back: "6" });
  assert.deepEqual(readDraft(text, "second"), {});
});

test("what cannot be read is no draft", () => {
  for (const text of ["", "{", "null", "7", '{"of":"first"}']) {
    assert.deepEqual(readDraft(text, "first"), {});
  }
});

test("the boxes get their values again, and only boxes that are on the page", () => {
  const boxes = [...line(""), { name: "back", type: "text", value: "" }];

  assert.equal(fillIn(boxes, { way: "differs", back: "6", gone: "9" }), true);

  assert.deepEqual(typedIn(boxes), { way: "differs", back: "6" });
});

test("a hidden box is the page's own, and is never filled", () => {
  const box = { name: "after", type: "hidden", value: "now" };

  assert.equal(fillIn([box], { after: "then" }), false);
  assert.equal(box.value, "now");
});

test("a name that every object has is no typed value", () => {
  const box = { name: "constructor", type: "text", value: "" };

  assert.equal(fillIn([box], {}), false);
  assert.equal(box.value, "");
});
