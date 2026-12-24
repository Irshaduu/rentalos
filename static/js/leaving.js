// Asks before a page is left with something typed and not saved, like New estimate
// (docs/DESIGN.md, New estimate).
//
// A tap on a link is asked about on our own card, the same on every device
// (templates/components/leave_card.html). A reload, a closed tab and the browser's own Back belong to
// the browser, and it asks about them itself where it can. An iPhone never does (WebKit bug 219102),
// so there they leave with no question, and no page can stop them.
//
// A form asks for it with data-ask-leaving. data-unsaved on it says that something is typed and not
// saved: the server writes it on a form that comes back, and this file when somebody types.

// Whether a tap on a link leaves the page: not one that opens a new tab, a file or a call, nor one
// that goes to a place on this page.
export function leavesThePage(link, here) {
  const { protocol, hash } = new URL(link.href);
  return (
    ["http:", "https:"].includes(protocol) &&
    ["", "_self"].includes(link.target) &&
    !link.hasAttribute("download") &&
    !(hash !== "" && link.href.split("#")[0] === here.split("#")[0])
  );
}

// Whether a click asks the browser for a new tab or window, with a key held down.
export function opensBeside(event) {
  return event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
}

// Whether this box holds something to lose. A search only finds.
export function isWorthKeeping(box) {
  return box.type !== "search";
}

if (typeof document !== "undefined") {
  const card = document.getElementById("leave-card");
  const isUnsaved = () => document.querySelector("form[data-ask-leaving][data-unsaved]") !== null;
  let goingTo = null;
  let agreed = false;

  function keepInMind({ target }) {
    agreed = false;
    const form = target.form ?? target.closest?.("form");
    if (form && "askLeaving" in form.dataset && isWorthKeeping(target)) {
      form.dataset.unsaved = "";
    }
  }
  document.addEventListener("input", keepInMind);
  // A button that changes the form, like one that adds an item, types nothing.
  document.addEventListener("click", ({ target }) => {
    const button = target.closest("form[data-ask-leaving] button[name]");
    if (button) {
      keepInMind({ target: button });
    }
  });

  // A link that opens a box, or that htmx follows, was stopped already.
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[href]");
    if (
      link &&
      !event.defaultPrevented &&
      !opensBeside(event) &&
      leavesThePage(link, window.location.href) &&
      isUnsaved()
    ) {
      event.preventDefault();
      goingTo = link.href;
      card.showModal();
    }
  });
  card?.querySelector("[data-leave]").addEventListener("click", () => {
    agreed = true;
    card.close();
    window.location.assign(goingTo);
  });

  window.addEventListener("pageshow", () => {
    agreed = false;
  });
  window.addEventListener("beforeunload", (event) => {
    // A form on its way takes what was typed along (busy.js).
    const isSent = document.querySelector('form[data-sending="sent"]') !== null;
    if (!isSent && !agreed && isUnsaved()) {
      event.preventDefault();
    }
  });
}
