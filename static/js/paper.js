// The page of a paper (docs/rules/papers.md, PAPER-6; ADR-0023): how its file leaves. A phone shares
// the PDF itself through its own share menu, so it goes straight into WhatsApp. A laptop downloads
// it. On both, Print opens it, and its own Print is the one that keeps the true size.
//
// The buttons are links that work with no script (templates/components/paper_buttons.html). This
// module only shows the ones that fit the device, and does the sharing.
//
// Of a paper whose every print is kept, like the Loading Sheet, they stand in a form. Its file is made
// by a tap alone, never as the page opens, or a look at the page would count as a print.

// How long a file the page holds may still be shared, in milliseconds. An older one is asked for
// again, so a page left open never sends a paper as it was before it changed.
export const KEPT_FOR = 5 * 60 * 1000;
// How long the server has to send the file. The first one after a start is slow.
const WAIT = 30_000;

// Whether this browser can share this file. Many can share only words, and some nothing.
export function sharesFiles(browser, file) {
  return typeof browser.canShare === "function" && browser.canShare({ files: [file] });
}

// The buttons this device shows. A laptop downloads even when it could share: WhatsApp stands in a
// browser's tab there, and no share list reaches it.
//
// `alone` is a page kept on an iPhone's Home Screen, which opens with no browser around it. A PDF
// that opens there has no way back, and the share menu can print it, so Share stands by itself.
export function waysOut({ shares, touch, alone }) {
  const share = shares && touch;
  return { share, download: !share, print: !(share && alone) };
}

export function stillGood(kept, now) {
  return kept !== null && now - kept.at < KEPT_FOR;
}

// The name the server gave the file in its answer, which is the newest one; or the page's.
export function nameOf(disposition, pages) {
  return /filename="([^"]+)"/.exec(disposition ?? "")?.[1] ?? pages;
}

// Everything below needs a browser.

// The file, with the moment it came. None when the answer is a page: the person was signed out, or
// may not open it any more.
async function ask(button) {
  const send = button.form ? { method: "POST", body: new FormData(button.form) } : {};
  const answer = await fetch(button.dataset.pdf, { ...send, signal: AbortSignal.timeout(WAIT) });
  if (answer.status >= 500) {
    throw new Error("The server made no PDF.");
  }
  if (answer.headers.get("Content-Type") !== "application/pdf") {
    return null;
  }
  const name = nameOf(answer.headers.get("Content-Disposition"), button.dataset.fileName);
  const file = new File([await answer.blob()], name, { type: "application/pdf" });
  return { file, at: Date.now() };
}

function startSharing(button) {
  const said = document.querySelector("[data-paper-said]");
  const sent = document.querySelector("[data-paper-sent]");
  let kept = null;
  let sayIt = sent !== null;

  // Tells the server that the paper goes to the customer now, until one tap got through. The share
  // menu never waits for it, and it goes on when the phone turns to another app.
  function saySent() {
    if (sayIt) {
      sayIt = false;
      const told = { method: "POST", body: new FormData(sent), keepalive: true, redirect: "error" };
      fetch(sent.action, told)
        .then((answer) => {
          sayIt = !answer.ok;
        })
        .catch(() => {
          sayIt = true;
        });
    }
  }

  async function whileBusy(work) {
    button.setAttribute("aria-busy", "true");
    try {
      return await work();
    } finally {
      button.removeAttribute("aria-busy");
    }
  }

  async function share() {
    said.textContent = "";
    if (!stillGood(kept, Date.now())) {
      kept = null;
      try {
        kept = await ask(button);
      } catch {
        said.textContent = said.dataset.notHere;
        return;
      }
      if (!kept) {
        // The page opens again and says why, like the sign-in page. Never a reload, which could send
        // a form a second time.
        window.location.assign(window.location.pathname + window.location.search);
        return;
      }
    }
    saySent();
    try {
      // The file alone: Safari drops a file that comes with words.
      await navigator.share({ files: [kept.file] });
      if (button.form) {
        // It went, and the paper can change before the next tap, which then asks for it again.
        kept = null;
      }
    } catch (error) {
      // AbortError: the person closed the share menu. Else the file came too long after the tap for
      // the browser. It is here now, so the next tap shares it at once.
      if (error.name !== "AbortError") {
        said.textContent = said.dataset.notShared;
      }
    }
  }

  button.addEventListener("click", () => {
    // Enter reaches a busy button too.
    if (!button.hasAttribute("aria-busy")) {
      whileBusy(share);
    }
  });

  // Asked for as the page opens, so it is ready at the tap. One that does not come is asked for again
  // then.
  if (!button.form) {
    whileBusy(async () => {
      kept = await ask(button).catch(() => null);
    });
  }
}

if (typeof document !== "undefined") {
  const button = document.querySelector('[data-way="share"]');
  if (button) {
    const ways = waysOut({
      shares: sharesFiles(navigator, new File([""], "a.pdf", { type: "application/pdf" })),
      touch: matchMedia("(pointer: coarse)").matches,
      alone: navigator.standalone === true,
    });
    for (const way of document.querySelectorAll("[data-way]")) {
      way.hidden = !ways[way.dataset.way];
    }
    if (ways.share) {
      startSharing(button);
    }
  }
}
