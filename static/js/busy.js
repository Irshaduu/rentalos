// How every form is sent (docs/DESIGN.md, Weak signal).
//
// The busy button: after the first tap, the button shows it is busy, and a second tap or Enter
// sends nothing, so a double tap never sends a form twice (SIGN-24). It only shows that the first
// tap is on its way: the server still refuses a double save (docs/ARCHITECTURE.md).
//
// Two marks. data-sending on the form is the guard: a second submit stops, whichever button or key
// sent it. aria-busy on the tapped button is what people see (components.css shows a turning ring)
// and what a screen reader hears. The button is never disabled: a disabled button's name and value
// are left out of what the form sends, and the developer's earlier project found that disabling it
// does not stop an Enter already on its way.
//
// Nothing typed is lost with no internet. The browser would put its own error page in the place of
// ours, and everything typed would be gone. So a form that saves first asks the server whether it
// answers. With no answer nothing is sent: the page stays as it is, its button is free again, and
// a notice says so (templates/components/not_sent.html). navigator.onLine cannot tell: with the
// Wi-Fi on and no internet behind it, it says true (measured in that project).
//
// A form that htmx sends, like one in a box, goes the same way. Its answer may stay on the page,
// so its button is freed when the answer is there.

// Says whether the site works, and nothing else (config/health.py).
const HEALTH = "/health/";
// How long the server has for its answer before a send, in milliseconds: room for a slow phone
// that opens a new connection.
export const ANSWER_LIMIT = 6000;
// The same for a form whose answer opens in a tab of its own. A tap may open one for only about 5
// seconds, and after that the browser stops it with no word. So a slow answer ends in our notice.
export const BESIDE_ANSWER_LIMIT = 4000;
// How long a send may be on its way before its form is free again. The server never saves twice,
// and never emails a second code for one form, so a second tap after a send that was only slow does
// no harm.
export const SEND_LIMIT = 15000;

// The same for a form whose answer opens in another tab, or is a file to keep, so its page stays as it
// is (data-answers-beside). Long enough for a double tap to send nothing.
export const BESIDE_LIMIT = 2000;

const timers = new WeakMap();

// Whether this submit may go. The first one may: the form is marked as sending, and the tapped
// button as busy. Every later one stops.
export function claim(form, button) {
  if ("sending" in form.dataset) {
    return false;
  }
  form.dataset.sending = "asking";
  button?.setAttribute("aria-busy", "true");
  return true;
}

// Frees a form again. Its busy button may stand outside it, so it is looked for among the form's
// own elements, wherever they are on the page.
export function free(form) {
  clearTimeout(timers.get(form));
  delete form.dataset.sending;
  for (const element of form.elements) {
    if (element.getAttribute("aria-busy") === "true") {
      element.removeAttribute("aria-busy");
    }
  }
}

// Frees every form on the page again. For a page the browser shows from its memory after Back: the
// marks from before would stop its forms for good.
export function release(root) {
  root.querySelectorAll("form[data-sending]").forEach(free);
}

// Whether the answer of this form opens in another tab, or is a file to keep.
function answersBeside(form) {
  return "answersBeside" in form.dataset;
}

// How long the server has for its answer before this form is sent.
export function answerLimit(form) {
  return answersBeside(form) ? BESIDE_ANSWER_LIMIT : ANSWER_LIMIT;
}

// The form is on its way now. A send that never leaves the page, like one the person stopped,
// frees its form after a while, so its button is never dead until a reload.
export function goes(form) {
  form.dataset.sending = "sent";
  const limit = answersBeside(form) ? BESIDE_LIMIT : SEND_LIMIT;
  timers.set(form, setTimeout(free, limit, form));
}

// Whether a send saves something. A search only reads, so nothing typed is lost with it. The
// attributes are read, never form.method: a box named method would take its place there.
export function saves(form, button) {
  const method = button?.getAttribute("formmethod") ?? form.getAttribute("method") ?? "get";
  return method.toLowerCase() === "post";
}

// What the server says before a send: "works"; "broken", when it answers and cannot work, like
// with its database down; or "silent", when no answer came in time.
export async function askServer(ask, limit = ANSWER_LIMIT) {
  const late = new AbortController();
  const timer = setTimeout(() => late.abort(), limit);
  try {
    const answer = await ask(HEALTH, { cache: "no-store", signal: late.signal });
    return answer.ok ? "works" : "broken";
  } catch {
    return "silent";
  } finally {
    clearTimeout(timer);
  }
}

// What went wrong with an ask that htmx sent; null when nothing did. A form was on its way when
// its answer got lost, so nobody can say that it was not saved: "lost". The same when the server
// failed on it, because it may have failed after the save: "failed". An ask that only reads, like a
// link that opens a box, is "silent" or "broken". A refused form (422) comes back with its own words, and
// one with a file that is too big for the server (413, config/refusals.py) has none.
export function problemOf(status, saving) {
  if (status === undefined) {
    return saving ? "lost" : "silent";
  }
  if (status >= 500) {
    return saving ? "failed" : "broken";
  }
  if (saving && status === 413) {
    return "big";
  }
  return saving && status >= 400 && status !== 422 ? "refused" : null;
}

// The words for a problem, from the notice itself, so they can be translated. A page of the app
// has words of its own for a form that saves.
export function wordsFor(words, problem, saving) {
  return (saving && words[`${problem}Saving`]) || words[problem];
}

// Whether an ask came from inside a form whose save did not go, like what is free while a person
// types a count. It may stand in line behind the save, and its answer says nothing about it.
export function isAskOf(unsaved, asker) {
  return Boolean(unsaved) && asker !== unsaved && unsaved.contains(asker);
}

// Sends a form as a tap on this button does. For HTMLFormElement.requestSubmit() on an iPhone that
// stays at iOS 15, which does not have it. A form sent with no button gets one for that moment, that
// nobody sees.
export function requestSubmit(button) {
  if (button) {
    button.click();
    return;
  }
  const own = this.ownerDocument.createElement("button");
  own.hidden = true;
  this.append(own);
  own.click();
  own.remove();
}

// Everything below needs a browser.

// It has its words from the start: with no internet, nothing more can be asked for.
function startNotice(notice) {
  // The form whose save the notice is about, while it shows.
  let unsaved = null;

  function hide() {
    unsaved = null;
    notice.hidden = true;
  }

  // On a page at the top of the screen, over everything, because the tapped button may be far
  // down. In an open box at its end, under its button. A form that is not the end of its box, like
  // an item's photo, stands in a part marked data-notice-place, and the notice goes there.
  function show(tapped, problem, saving) {
    if (isAskOf(unsaved, tapped)) {
      return;
    }
    unsaved = saving ? tapped : null;
    // What was tapped may be gone, with another box open by now.
    const box = tapped.closest("dialog[open]") ?? document.querySelector("dialog[open]");
    const part = tapped.closest("[data-notice-place]");
    (box?.contains(part) ? part : (box ?? document.body)).append(notice);
    notice.hidden = false;
    notice.querySelector(".notice__text").textContent = wordsFor(notice.dataset, problem, saving);
    if (box) {
      notice.scrollIntoView({ block: "nearest" });
    } else {
      notice.showPopover?.();
    }
  }

  notice.querySelector(".notice__close").addEventListener("click", hide);
  // It goes with its box, and comes back out of it: the box's next content takes the old one's
  // place, with all that stands in it. A close never bubbles, so it is caught on its way down.
  document.addEventListener("close", hide, true);
  document.addEventListener("htmx:before:swap", ({ detail, defaultPrevented }) => {
    // An error page is never swapped in, nor an answer that comes too late (box.js), and the
    // notice stays. It also stays over an ask of the form that was not saved, until the form is
    // sent again or a person closes it.
    const { swap, sourceElement, target } = detail.ctx;
    if (swap === "none" || defaultPrevented) {
      return;
    }
    if (isAskOf(unsaved, sourceElement) && !target.contains(notice)) {
      return;
    }
    hide();
    document.body.append(notice);
  });
  return { show, hide };
}

function startSending() {
  const notice = startNotice(document.getElementById("not-sent"));
  // The forms whose send the server has answered for: their next submit is the real one.
  const answered = new WeakSet();

  async function askThenSend(form, button) {
    notice.hide();
    const box = form.closest("dialog[open]");
    const answer = await askServer(fetch, answerLimit(form));
    // Closed or replaced meanwhile: the person took it back, so nothing goes.
    if (!form.isConnected || (box && !box.open)) {
      free(form);
      return;
    }
    if (answer !== "works") {
      free(form);
      notice.show(form, answer, true);
      return;
    }
    answered.add(form);
    form.requestSubmit(button);
    // A box was emptied meanwhile, and the browser says which.
    if (form.dataset.sending !== "sent") {
      answered.delete(form);
      free(form);
    }
  }

  // Caught on its way down, so it comes before htmx, which listens on the form itself.
  document.addEventListener(
    "submit",
    (event) => {
      const { target: form, submitter: button } = event;
      if (answered.delete(form)) {
        goes(form);
        return;
      }
      if (claim(form, button)) {
        if (!saves(form, button)) {
          goes(form);
          return;
        }
        askThenSend(form, button ?? undefined);
      }
      event.preventDefault();
      event.stopPropagation();
    },
    true,
  );

  // htmx has its answer, or none. A form on its way to another page stays busy until it is there.
  document.addEventListener("htmx:finally:request", ({ target, detail }) => {
    if (target.matches?.("form") && !detail.ctx.keepIndicators) {
      free(target);
    }
  });

  function tell(target, status) {
    if (!(target instanceof Element)) {
      return;
    }
    const saving = target.matches("form") && saves(target);
    const problem = problemOf(status, saving);
    if (!target.isConnected) {
      // Its box shows something else by now, so a form that was refused is not seen either.
      if (saving && (problem || status === 422)) {
        notice.show(target, "late", saving);
      }
    } else if (problem) {
      notice.show(target, problem, saving);
    } else if (status !== 422 && target.matches("a[href]")) {
      // Not found, or not open to this role: that page says so itself.
      location.assign(target.href);
    }
  }
  // An error after the answer came is a fault in our own code, not in the send.
  document.addEventListener("htmx:error", ({ detail }) => {
    if (detail.ctx && !detail.ctx.response) {
      tell(detail.ctx.sourceElement, undefined);
    }
  });
  document.addEventListener("htmx:response:error", ({ detail }) => {
    tell(detail.ctx.sourceElement, detail.ctx.response.status);
  });

  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      release(document);
      notice.hide();
    }
  });
}

if (typeof document !== "undefined") {
  // Every page loads this file, so photo.js has it too.
  HTMLFormElement.prototype.requestSubmit ??= requestSubmit;
  startSending();
}
