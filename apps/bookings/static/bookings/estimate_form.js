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

if (typeof document !== "undefined") {
  const form = () => document.getElementById("estimate");

  document.addEventListener("htmx:before:request", ({ detail: { ctx } }) => {
    if (ctx.request.form === form()) {
      ctx.request.body = asItIsNow(new FormData(form()), ctx.request.body.get("do"));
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
  document.addEventListener("input", ({ target }) => {
    if (target.id) {
      lightTheTyped(target);
    }
  });

  // A count is ready to type over. Enter after it goes back to the search, for the next item.
  document.addEventListener("focusin", ({ target }) => {
    if (target.matches("#item-lines .stepper input")) {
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
