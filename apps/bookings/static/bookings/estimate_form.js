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

// What a person has typed of a count while its box is not there yet, after one more key.
export function typedAhead(soFar, key) {
  if (/^[0-9]$/.test(key)) {
    return soFar + key;
  }
  return key === "Backspace" ? soFar.slice(0, -1) : soFar;
}

if (typeof document !== "undefined") {
  const form = () => document.getElementById("estimate");
  const boxInUse = () => form()?.querySelector(":is(input, select, textarea):focus") ?? null;

  // Of each ask: the box that had the keyboard at its tap, and the one that its answer wants.
  const asks = new WeakMap();
  // The box that an answer gave the keyboard to, until somebody types in it.
  let given = null;

  // An ask that waits looks up its line (hx-sync) again when its turn comes. The button of a second
  // tap can be gone from the page by then, with nothing to inherit it from, and every ask behind it,
  // also a save, would stand still. So each one that asks holds it itself.
  document.addEventListener("htmx:config:request", ({ detail: { ctx } }) => {
    if (ctx.request.form === form() && ctx.sourceElement !== form()) {
      ctx.sourceElement.setAttribute("hx-sync", "#estimate:queue all");
      asks.set(ctx, { boxAtTheTap: boxInUse() });
    }
  });
  document.addEventListener("htmx:before:request", ({ detail: { ctx } }) => {
    if (ctx.request.form === form()) {
      ctx.request.body = asItIsNow(new FormData(form()), ctx.request.body.get("do"));
    }
  });

  // htmx gives the keyboard to what has autofocus in an answer, and Safari does it as soon as that
  // stands on the page. On a weak signal the answer about a tapped venue can come while the next box
  // is typed in. So an ask gives it here, as the last thing, and only when nobody has gone on. A
  // refused save is no ask: its first wrong box always gets the keyboard.
  document.addEventListener("htmx:before:swap", ({ detail: { ctx, tasks } }) => {
    const ask = asks.get(ctx);
    if (ask) {
      const boxes = tasks.flatMap(({ fragment }) => [...fragment.querySelectorAll("[autofocus]")]);
      boxes.forEach((box) => box.removeAttribute("autofocus"));
      ask.boxWanted = boxes[0];
    }
  });
  document.addEventListener("htmx:after:swap", ({ detail: { ctx } }) => {
    const { boxAtTheTap, boxWanted } = asks.get(ctx) ?? {};
    if (boxWanted && !hasGoneOn(boxInUse(), boxAtTheTap, given)) {
      boxWanted.focus();
      given = boxWanted;
    }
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
    if (target === given) {
      given = null;
    }
    if (target.id) {
      lightTheTyped(target);
    }
  });

  // The line of a tapped item comes with the answer. The count that is typed meanwhile waits for it
  // here, by what the button asks, and a digit is never lost.
  const waiting = new Map();
  let lastTapped = null;
  document.addEventListener("click", ({ target }) => {
    const button = target.closest('[name="do"][value^="item:"]');
    if (button) {
      lastTapped = button.value;
      waiting.set(lastTapped, "");
    }
  });
  document.addEventListener("keydown", (event) => {
    const isPlain = !event.ctrlKey && !event.metaKey && !event.altKey;
    if (waiting.has(lastTapped) && boxInUse() === null && isPlain) {
      waiting.set(lastTapped, typedAhead(waiting.get(lastTapped), event.key));
    }
  });
  document.addEventListener("htmx:after:swap", ({ detail: { ctx } }) => {
    waiting.delete(ctx.request.body?.get?.("do"));
  });

  // A count is ready to type over, or to go on with. Enter after it goes back to the search, for the
  // next item.
  document.addEventListener("focusin", ({ target }) => {
    if (!target.matches("#item-lines .stepper input")) {
      return;
    }
    const asked = target.name.replace(/^line-(.+)-pieces$/, "item:$1");
    const typed = waiting.get(asked);
    waiting.delete(asked);
    if (typed) {
      target.value = typed;
      target.setSelectionRange(typed.length, typed.length);
      target.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      target.select();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.matches("#item-lines .stepper input")) {
      event.preventDefault();
      document.getElementById("item_q").focus();
    }
  });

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
