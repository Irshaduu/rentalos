// Tests for the estimate form's own script, with Node's own test runner (ADR-0018):
//
//     node --test "tests/js/*.test.js"

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  asItIsNow,
  hasGoneOn,
  isEmpty,
  isTheTyped,
  savesOnEnter,
  typedAhead,
} from "../../apps/bookings/static/bookings/estimate_form.js";

test("an ask that waited sends the boxes of now, with what it wanted", () => {
  const boxes = [
    ["event", "Wedding"],
    ["line-1-pieces", "4"],
  ];

  assert.equal(
    asItIsNow(boxes, "item:2").toString(),
    "event=Wedding&line-1-pieces=4&do=item%3A2",
  );
});

test("a save wants nothing more, so it stays a save", () => {
  assert.equal(asItIsNow([["event", "Wedding"]], null).toString(), "event=Wedding");
});

test("a usual event is lit however it is typed", () => {
  assert.equal(isTheTyped(" Wedding\n", "wedding "), true);
  assert.equal(isTheTyped("Wedding", "Wedding party"), false);
});

test("a borrowed item is empty until more than its 1 piece is typed", () => {
  const piece = { name: "borrowed-1-pieces", value: "1" };

  assert.equal(isEmpty([{ name: "borrowed-1-name", value: " " }, piece]), true);
  assert.equal(isEmpty([{ name: "borrowed-1-name", value: "Arch" }, piece]), false);
  // One that has left: its cost is not known yet, and it has no other box.
  assert.equal(isEmpty([{ name: "borrowed-1-cost", value: "" }]), false);
});

test("an answer takes the keyboard only from a person who did not go on", () => {
  const [venue, search, pieces] = ["venue_q", "item_q", "line-1-pieces"];

  assert.equal(hasGoneOn(search, venue, null), true);
  // A tap on a button leaves the keyboard in no box, or in the box it was in.
  assert.equal(hasGoneOn(null, venue, null), false);
  assert.equal(hasGoneOn(venue, venue, null), false);
  assert.equal(hasGoneOn(search, null, null), true);
  // Two items tapped quickly: the answer about the first one gave the keyboard to its count.
  assert.equal(hasGoneOn(pieces, search, pieces), false);
});

test("Enter saves only the customer or the venue that is added in place", () => {
  assert.equal(savesOnEnter("new_customer-phone"), "save_customer");
  assert.equal(savesOnEnter("new_venue-town"), "save_venue");
  for (const box of ["customer_q", "venue_q", "item_q", "event", "line-1-pieces", ""]) {
    assert.equal(savesOnEnter(box), null, box);
  }
});

test("a count typed before its box is there keeps every digit", () => {
  const typed = (...keys) => keys.reduce(typedAhead, { typed: "", typeOver: true }).typed;

  assert.equal(typed("1", "2"), "12");
  assert.equal(typed("1", "3", "Backspace", "2"), "12");
  assert.equal(typed("Backspace", "Tab", "a", "4"), "4");
});

test("a second tap on the item keeps its count, ready to type over", () => {
  const tapped = { typed: "12", typeOver: true };

  assert.equal(typedAhead(tapped, "Tab").typed, "12");
  assert.equal(["1", "2"].reduce(typedAhead, tapped).typed, "12");
  assert.equal(typedAhead(tapped, "Backspace").typed, "");
});
