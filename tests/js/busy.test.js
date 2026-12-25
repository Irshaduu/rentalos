// Tests for static/js/busy.js, with Node's own test runner (ADR-0018):
//
//     node --test "tests/js/*.test.js"
//
// They test the plain functions on stand-in forms and buttons. The real taps are checked in a
// browser.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  ANSWER_LIMIT,
  BESIDE_ANSWER_LIMIT,
  BESIDE_LIMIT,
  SEND_LIMIT,
  answerLimit,
  askServer,
  claim,
  free,
  goes,
  isAskOf,
  problemOf,
  release,
  requestSubmit,
  saves,
  wordsFor,
} from "../../static/js/busy.js";

function withAttributes(attributes = {}) {
  const held = new Map(Object.entries(attributes));
  return {
    getAttribute: (name) => held.get(name) ?? null,
    setAttribute: (name, value) => held.set(name, String(value)),
    removeAttribute: (name) => held.delete(name),
  };
}

const fakeButton = withAttributes;
const isBusy = (button) => button.getAttribute("aria-busy") === "true";

// A form's elements hold every box and button that belongs to it, also one that stands outside it.
function fakeForm(...elements) {
  return { ...withAttributes(), dataset: {}, elements };
}

function fakePage(...forms) {
  return {
    querySelectorAll(selector) {
      assert.equal(selector, "form[data-sending]");
      return forms.filter((form) => "sending" in form.dataset);
    },
  };
}

test("SIGN-24: the first tap sends the form and shows its button busy", () => {
  const button = fakeButton();
  const form = fakeForm(button);

  assert.equal(claim(form, button), true);
  assert.equal(isBusy(button), true);
});

test("SIGN-24: a second tap or Enter sends nothing while the form is sending", () => {
  const button = fakeButton();
  const form = fakeForm(button);
  claim(form, button);

  assert.equal(claim(form, button), false);
  assert.equal(claim(form, undefined), false);
});

test("SIGN-24: a tap on another button of the same form sends nothing", () => {
  const first = fakeButton();
  const second = fakeButton();
  const form = fakeForm(first, second);
  claim(form, first);

  assert.equal(claim(form, second), false);
  assert.equal(isBusy(second), false);
});

test("each form has its own guard", () => {
  const sent = fakeForm(fakeButton());
  claim(sent, undefined);
  const button = fakeButton();

  assert.equal(claim(fakeForm(button), button), true);
});

test("SIGN-24: a form sent with Enter and no button still sends only once", () => {
  const form = fakeForm();

  assert.equal(claim(form, undefined), true);
  assert.equal(claim(form, undefined), false);
});

test("after Back, the page's forms send again and no button looks busy", () => {
  const button = fakeButton();
  const form = fakeForm(button);
  claim(form, button);

  release(fakePage(form));

  assert.equal(isBusy(button), false);
  assert.equal(claim(form, button), true);
});

test("a send that never leaves the page frees its form after a while", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const button = fakeButton();
  const form = fakeForm(button);
  claim(form, button);
  goes(form);

  assert.equal(form.dataset.sending, "sent");
  t.mock.timers.tick(SEND_LIMIT - 1);
  assert.equal(claim(form, button), false);
  t.mock.timers.tick(1);
  assert.equal(isBusy(button), false);
  assert.equal(claim(form, button), true);
});

test("a form whose answer opens beside its page is soon free, after a double tap", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const button = fakeButton();
  const form = fakeForm(button);
  form.dataset.answersBeside = "";
  claim(form, button);
  goes(form);

  t.mock.timers.tick(BESIDE_LIMIT - 1);
  assert.equal(claim(form, button), false);
  t.mock.timers.tick(1);
  assert.equal(isBusy(button), false);
  assert.equal(claim(form, button), true);
});

test("a form freed and sent again keeps its guard past the first send's time", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const button = fakeButton();
  const form = fakeForm(button);
  claim(form, button);
  goes(form);
  t.mock.timers.tick(SEND_LIMIT - 1);
  free(form);
  claim(form, button);

  t.mock.timers.tick(SEND_LIMIT);

  assert.equal(isBusy(button), true);
  assert.equal(claim(form, button), false);
});

test("a form that posts saves, and a search does not", () => {
  const posts = { ...fakeForm(), ...withAttributes({ method: "post" }) };

  assert.equal(saves(posts, null), true);
  assert.equal(saves(posts, fakeButton()), true);
  assert.equal(saves(fakeForm(), fakeButton()), false);
  assert.equal(saves({ ...fakeForm(), ...withAttributes({ method: "GET" }) }, null), false);
});

test("a button's own method wins, and a box named method changes nothing", () => {
  // The browser puts a box named method in the place of form.method.
  const posts = { ...fakeForm(), ...withAttributes({ method: "POST" }), method: fakeButton() };

  assert.equal(saves(posts, null), true);
  assert.equal(saves(posts, fakeButton({ formmethod: "get" })), false);
});

test("the server works, or answers that it cannot", async () => {
  const asked = [];
  const answers = (ok) => async (address, options) => {
    asked.push([address, options.cache]);
    return { ok };
  };

  assert.equal(await askServer(answers(true)), "works");
  assert.equal(await askServer(answers(false)), "broken");
  assert.deepEqual(asked, [
    ["/health/", "no-store"],
    ["/health/", "no-store"],
  ]);
});

test("no internet is a server that says nothing", async () => {
  const fails = async () => {
    throw new TypeError("Failed to fetch");
  };

  assert.equal(await askServer(fails), "silent");
});

test("a server that says nothing in time is given up", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let answer = "waiting";
  const never = (address, { signal }) =>
    new Promise((resolve, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason));
    });
  const asked = askServer(never).then((said) => {
    answer = said;
  });

  t.mock.timers.tick(ANSWER_LIMIT - 1);
  await Promise.resolve();
  assert.equal(answer, "waiting");
  t.mock.timers.tick(1);
  await asked;
  assert.equal(answer, "silent");
});

test("a form that opens a tab waits less, because a tap may open one for about 5 seconds", async (t) => {
  const plain = fakeForm();
  const beside = fakeForm();
  beside.dataset.answersBeside = "";
  assert.equal(answerLimit(plain), ANSWER_LIMIT);
  assert.equal(answerLimit(beside), BESIDE_ANSWER_LIMIT);
  assert.ok(BESIDE_ANSWER_LIMIT < 5000);

  t.mock.timers.enable({ apis: ["setTimeout"] });
  let answer = "waiting";
  const never = (address, { signal }) =>
    new Promise((resolve, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason));
    });
  const asked = askServer(never, answerLimit(beside)).then((said) => {
    answer = said;
  });
  t.mock.timers.tick(BESIDE_ANSWER_LIMIT);
  await asked;
  assert.equal(answer, "silent");
});

test("an answer lost on its way back never says the form was not saved", () => {
  assert.equal(problemOf(undefined, true), "lost");
  assert.equal(problemOf(undefined, false), "silent");
});

test("a server that failed on a save never says the form was not saved", () => {
  assert.equal(problemOf(500, true), "failed");
  assert.equal(problemOf(503, true), "failed");
  assert.equal(problemOf(503, false), "broken");
});

test("a form refused with its own words needs no notice, and any other refusal does", () => {
  assert.equal(problemOf(422, true), null);
  assert.equal(problemOf(403, true), "refused");
  assert.equal(problemOf(413, true), "big");
  // A link's own page says why it does not open.
  assert.equal(problemOf(404, false), null);
});

test("a form that saves says Not saved, where the page has such words", () => {
  const app = { silent: "No internet.", silentSaving: "Not saved." };

  assert.equal(wordsFor(app, "silent", true), "Not saved.");
  assert.equal(wordsFor(app, "silent", false), "No internet.");
  assert.equal(wordsFor({ silent: "No internet." }, "silent", true), "No internet.");
});

test("an ask from inside a form that was not saved is told from its next save", () => {
  const ask = {};
  const form = { contains: (element) => element === ask || element === form };

  assert.equal(isAskOf(form, ask), true);
  assert.equal(isAskOf(form, form), false);
  assert.equal(isAskOf(form, {}), false);
  // The notice is not about a save.
  assert.equal(isAskOf(null, ask), false);
});

// An iPhone that stays at iOS 15 has no requestSubmit() of its own.
test("a form is sent as with a tap on its button, or on one that nobody sees", () => {
  const taps = [];
  const buttonOf = (name) => ({ name, click: () => taps.push(name), remove: () => taps.push("gone") });
  const own = buttonOf("own");
  const form = {
    ownerDocument: { createElement: () => own },
    append: (button) => taps.push(`${button.name} is there`),
  };

  requestSubmit.call(form, buttonOf("save"));
  assert.deepEqual(taps, ["save"]);

  requestSubmit.call(form);
  assert.deepEqual(taps, ["save", "own is there", "own", "gone"]);
  assert.equal(own.hidden, true);
});
