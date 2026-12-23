// The box (docs/DESIGN.md, Boxes): a link that htmx follows into #box opens it over the page, so
// the person never loses their place. One <dialog> serves every page (templates/app.html). What it
// shows is swapped in place, so it never slides in twice. It closes with its button, a tap on the
// shade beside it, Escape, or Back on an Android phone. It only shows: the server decides.
//
// A link to close it goes to the page it came from, for a box opened as a page of its own
// (templates/box_page.html). In a box over its page the same link only closes it.

// Whether a tap on the dialog itself landed beside its box, on the shade. A tap on the box's own
// padding has the dialog as its target too, and must not close a box someone is typing in.
export function onTheShade(edges, x, y) {
  return x < edges.left || x > edges.right || y < edges.top || y > edges.bottom;
}

if (typeof document !== "undefined") {
  const box = document.getElementById("box");

  document.addEventListener("htmx:after:swap", ({ detail }) => {
    // An error page is never swapped in (the htmx-config in templates/app.html), and still says
    // so here.
    if (detail.ctx.target !== box || detail.ctx.swap === "none") {
      return;
    }
    // On a page of its own the box is a card of the page, already there.
    if (box instanceof HTMLDialogElement && !box.open) {
      box.showModal();
    }
    // From its top, unless one part of it asks for the eye, like the first wrong box of a refused
    // form.
    box.scrollTop = 0;
    box.querySelector("[autofocus]")?.scrollIntoView({ block: "center" });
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
