// New estimate and Edit (templates/bookings/estimate_form.html). It only helps the hands: the server
// works out every number and time, and the page works with no script.

// What an ask sends: every box of the form as it is now, and what this ask wants. htmx reads the form
// when a button is tapped, but the asks of this form wait for each other. So one that waited would
// send the page as it was before the last answer, and an item that was just added would be missing.
export function asItIsNow(boxes, wanted) {
  const body = new URLSearchParams(boxes);
  body.delete("do");
  if (wanted) {
    body.set("do", wanted);
  }
  return body;
}

// Which of the usual events is the one that is typed.
export function isTheTyped(word, typed) {
  return word.trim().toLowerCase() === typed.trim().toLowerCase();
}

// Whether nothing is typed in a borrowed item yet, but for its 1 piece. The server adds no second one
// then. One that has left has no box for its name, only for its cost, so it is never empty.
export function isEmpty(boxes) {
  return (
    boxes.some(({ name }) => name.endsWith("-name")) &&
    boxes.every(({ name, value }) => name.endsWith("-pieces") || value.trim() === "")
  );
}

// Whether a person went on to another box while an ask was on its way. The answer then leaves the
// keyboard there: what they type would be lost, or land in another box. A box that only an answer
// before it gave the keyboard to is none of theirs, until they type in it.
export function hasGoneOn(boxNow, boxAtTheTap, boxGiven) {
  return boxNow !== null && boxNow !== boxAtTheTap && boxNow !== boxGiven;
}

// What a person has typed of a count while its box is not there yet, after one more key. After a tap
// on the item it is ready to type over, as it is in its box.
export function typedAhead({ typed, typeOver }, key) {
  const kept = typeOver ? "" : typed;
  if (/^[0-9]$/.test(key)) {
    return { typed: kept + key, typeOver: false };
  }
  return key === "Backspace"
    ? { typed: kept.slice(0, -1), typeOver: false }
    : { typed, typeOver };
}

// What Enter asks for in the boxes that add a customer or a venue in place, by the name of the box.
export function savesOnEnter(name) {
  return { new_customer: "save_customer", new_venue: "save_venue" }[name.split("-")[0]] ?? null;
}

if (typeof document !== "undefined") {
  const form = () => document.getElementById("estimate");
  const itemSearch = () => document.getElementById("item_q");
  // The name of the box that has the keyboard. An answer can bring a box back as a new one, and its
  // name stays.
  const boxInUse = () => form()?.querySelector(":is(input, select, textarea):focus")?.name ?? null;
  // What an ask wants, like one more item.
  const wantedBy = (ctx) => ctx.request.body?.get?.("do");

  // Of each ask: the box that had the keyboard at its tap, the words that the search for an item held
  // then, and the box that its answer wants.
  const asks = new WeakMap();
  // The box that an answer gave the keyboard to, until somebody types in it.
  let given = null;
  // The line of a tapped item comes with its answer. The count that is typed meanwhile waits here, by
  // what the button asks, and it is always for the item that was tapped last.
  const waiting = new Map();
  let lastTapped = null;

  // An ask that waits looks up its line (hx-sync) again when its turn comes. The button of a second
  // tap can be gone from the page by then, with nothing to inherit it from, and every ask behind it,
  // also a save, would stand still. So each one that asks holds it itself.
  document.addEventListener("htmx:config:request", ({ detail: { ctx } }) => {
    if (ctx.request.form === form() && ctx.sourceElement !== form()) {
      ctx.sourceElement.setAttribute("hx-sync", "#estimate:queue all");
      asks.set(ctx, { boxAtTheTap: boxInUse(), wordsAtTheTap: itemSearch()?.value });
    }
  });
  document.addEventListener("htmx:before:request", ({ detail: { ctx } }) => {
    if (ctx.request.form === form()) {
      ctx.request.body = asItIsNow(new FormData(form()), wantedBy(ctx));
    }
  });

  // htmx gives the keyboard to what has autofocus in an answer, and Safari does it as soon as that
  // stands on the page. On a weak signal the answer about a tapped venue can come while the next box
  // is typed in. So an ask gives it here, as the last thing, and only when nobody has gone on. A
  // refused save is no ask: its first wrong box always gets the keyboard.
  document.addEventListener("htmx:before:swap", ({ detail: { ctx, tasks } }) => {
    const ask = asks.get(ctx);
    if (!ask) {
      return;
    }
    const boxes = tasks.flatMap(({ fragment }) => [...fragment.querySelectorAll("[autofocus]")]);
    boxes.forEach((box) => box.removeAttribute("autofocus"));
    ask.boxWanted = boxes[0];
    // The answer about an item empties the search. When the next name is typed there already, the
    // search stays as it is, and so does its keyboard.
    const empties = tasks.findIndex(
      ({ target, fragment }) =>
        target.id === "item-search" && !fragment.querySelector("[aria-invalid]"),
    );
    if (empties >= 0 && itemSearch().value !== ask.wordsAtTheTap) {
      tasks.splice(empties, 1);
      ask.boxAtTheTap = null;
    }
  });
  document.addEventListener("htmx:after:swap", ({ detail: { ctx } }) => {
    const { boxAtTheTap, boxWanted } = asks.get(ctx) ?? {};
    const isForLater = waiting.has(lastTapped) && wantedBy(ctx) !== lastTapped;
    if (boxWanted && !isForLater && !hasGoneOn(boxInUse(), boxAtTheTap, given)) {
      boxWanted.focus();
      given = boxWanted.name ?? null;
    }
    fillWhatWaited(wantedBy(ctx));
  });

  // A usual event is written into its box with no ask. With no script the server does it.
  function lightTheTyped(box) {
    for (const button of document.querySelectorAll(`[data-fills="${box.id}"]`)) {
      button.setAttribute("aria-pressed", String(isTheTyped(button.textContent, box.value)));
    }
  }
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-fills]");
    if (button) {
      event.preventDefault();
      const box = document.getElementById(button.dataset.fills);
      box.value = button.textContent.trim();
      box.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });
  // Another borrowed item while one is still empty: that one takes the keyboard.
  document.addEventListener("click", ({ target }) => {
    if (target.closest('[value="new_borrowed"]')) {
      const rows = [...document.querySelectorAll("#borrowed-lines .borrowed-line")];
      const empty = rows
        .map((row) => [...row.querySelectorAll(".field__input")])
        .find((boxes) => isEmpty(boxes));
      empty?.[0].focus();
    }
  });
  document.addEventListener("input", ({ target }) => {
    if (target.name === given) {
      given = null;
    }
    if (target.id) {
      lightTheTyped(target);
    }
  });

  // A count is ready to type over. Enter after it goes back to the search, for the next item, also
  // while the line of the item is not there yet. There Enter would tap the item once more.
  document.addEventListener("click", ({ target }) => {
    const button = target.closest('[name="do"][value^="item:"]');
    if (button) {
      lastTapped = button.value;
      waiting.set(lastTapped, { typed: waiting.get(lastTapped)?.typed ?? "", typeOver: true });
    }
  });
  // A tap leaves the keyboard on its button, and in Safari on nothing that takes a key.
  const isAtTheTap = (element) =>
    element.value === lastTapped || !element.matches("a, button, input, select, summary, textarea");
  document.addEventListener("keydown", (event) => {
    const isInCount = event.target.matches("#item-lines .stepper input");
    const isAhead = waiting.has(lastTapped) && isAtTheTap(event.target);
    if (event.key === "Enter" && (isInCount || isAhead)) {
      event.preventDefault();
      itemSearch().focus();
      itemSearch().select();
    } else if (isAhead && !event.ctrlKey && !event.metaKey && !event.altKey) {
      waiting.set(lastTapped, typedAhead(waiting.get(lastTapped), event.key));
    }
  });
  document.addEventListener("focusin", ({ target }) => {
    if (target.matches("#item-lines .stepper input")) {
      target.select();
    }
  });
  function fillWhatWaited(asked) {
    const typed = waiting.get(asked)?.typed;
    const count = form()?.elements[asked?.replace(/^item:(.+)$/, "line-$1-pieces")];
    if (typed && count) {
      count.value = typed;
      if (count.matches(":focus")) {
        count.setSelectionRange(typed.length, typed.length);
      }
      count.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }
  // Its answer came, or none will.
  document.addEventListener("htmx:finally:request", ({ detail: { ctx } }) => {
    waiting.delete(wantedBy(ctx));
  });

  // Enter in the boxes of a new customer or a new venue saves that one, as a person at a laptop
  // expects. The first button of the form would only look again, and nothing would happen.
  document.addEventListener("keydown", (event) => {
    const button = event.key === "Enter" && !event.isComposing ? buttonOfPart(event.target) : null;
    if (button) {
      event.preventDefault();
      button.click();
    }
  });
  function buttonOfPart(box) {
    const part = box.matches("input") && savesOnEnter(box.name);
    return part ? form().querySelector(`button[value="${part}"]`) : null;
  }

  // Whether the times stand open is kept, so they stay open when the event moves them.
  document.addEventListener(
    "toggle",
    ({ target }) => {
      const kept = target.closest("#estimate-times")?.querySelector('[name="times_open"]');
      if (kept) {
        kept.value = target.open ? "1" : "";
      }
    },
    true,
  );

  // Nothing is booked while an item is short. The server refuses it too.
  document.addEventListener("htmx:after:swap", () => {
    const book = document.getElementById("book-now");
    if (book) {
      book.disabled = document.getElementById("items-short") !== null;
    }
  });
}
