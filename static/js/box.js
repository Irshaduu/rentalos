// The box (docs/DESIGN.md, Boxes): a link that htmx follows into #box opens it over the page, so
// the person never loses their place. One <dialog> serves every page (templates/app.html). What it
// shows is swapped in place, so it never slides in twice. It closes with its button, a tap on the
// shade beside it, Escape, or Back on an Android phone. It only shows: the server decides.
//
// A link to close it goes to the page it came from, for a box opened as a page of its own
// (templates/box_page.html). In a box over its page the same link only closes it.
//
// A form on a page has no box around it, like Business details. When it is refused, its first wrong
// box is brought into view here too.

// Whether a tap on the dialog itself landed beside its box, on the shade. A tap on the box's own
// padding has the dialog as its target too, and must not close a box someone is typing in.
export function onTheShade(edges, x, y) {
  return x < edges.left || x > edges.right || y < edges.top || y > edges.bottom;
}

// Whether an answer to something sent from the box comes too late to show there. It does when the
// box shows something else by now, which may hold half a form; and when the person closed it. Only
// a refused form (422) opens a closed box again, or nobody would know that it was not saved.
export function comesTooLate(isReplaced, isClosed, status) {
  return isReplaced || (isClosed && status !== 422);
}

// Where an answer went. The server can send one to another place than its ask named, like a question
// that opens over the form it is about (HX-Retarget). htmx then has only the name of that place.
export function placeOf(target, page) {
  return typeof target === "string" ? page.querySelector(target) : target;
}

// When another box takes the place of the one that had the keyboard, like Edit the item, the keyboard
// falls back to the page and a screen reader hears nothing. So it goes to the title of the new one,
// which is then read out. A part with autofocus has it already.
function keepTheKeyboard(box) {
  const { activeElement } = document;
  if (activeElement && activeElement !== document.body && activeElement !== box) {
    return;
  }
  const title = box.querySelector("#box-title");
  title?.setAttribute("tabindex", "-1");
  title?.focus({ preventScroll: true });
}

// Brings the part that asks for the eye, like the first wrong box of a refused form, to the middle.
// The browser alone would put it right under the page's top bar, with its label behind the bar.
function showWhatAsks(place) {
  place.querySelector("[autofocus]")?.scrollIntoView({ block: "center" });
}

if (typeof document !== "undefined") {
  const box = document.getElementById("box");

  // Every ask that was sent from the box, for the box, like a photo on its way.
  const sentFromTheBox = new WeakSet();
  document.addEventListener("htmx:before:request", ({ target, detail }) => {
    if (detail.ctx.target === box && box?.contains(target)) {
      sentFromTheBox.add(detail.ctx);
    }
  });

  // Caught first, so busy.js knows that nothing is put in.
  document.addEventListener(
    "htmx:before:swap",
    (event) => {
      const { ctx } = event.detail;
      if (!sentFromTheBox.has(ctx)) {
        return;
      }
      const isReplaced = !ctx.sourceElement.isConnected;
      const isClosed = box instanceof HTMLDialogElement && !box.open;
      if (comesTooLate(isReplaced, isClosed, ctx.response.status)) {
        // The page under the box still hears that something changed (HX-Trigger).
        event.preventDefault();
      }
    },
    true,
  );

  document.addEventListener("htmx:after:swap", ({ detail }) => {
    // An error page is never swapped in (the htmx-config in templates/app.html), and still says
    // so here.
    if (detail.ctx.swap === "none") {
      return;
    }
    if (placeOf(detail.ctx.target, document) !== box) {
      if (detail.ctx.response.status === 422) {
        showWhatAsks(document.getElementById("main"));
      }
      return;
    }
    // On a page of its own the box is a card of the page, already there.
    if (box instanceof HTMLDialogElement && !box.open) {
      // Closed after its answer was put in, and before htmx says so here: it stays closed too.
      if (sentFromTheBox.has(detail.ctx) && comesTooLate(false, true, detail.ctx.response.status)) {
        return;
      }
      box.showModal();
    } else {
      keepTheKeyboard(box);
    }
    // From its top, unless one part of it asks for the eye.
    box.scrollTop = 0;
    showWhatAsks(box);
  });

  document.addEventListener("click", (event) => {
    const { target } = event;
    const closer = target.closest("[data-box-close]");
    if (closer?.closest("dialog")) {
      event.preventDefault();
      closer.closest("dialog").close();
    } else if (
      target instanceof HTMLDialogElement &&
      onTheShade(target.getBoundingClientRect(), event.clientX, event.clientY)
    ) {
      target.close();
    }
  });
}
