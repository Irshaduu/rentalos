// Home and Godown are about today. A phone that wakes up in the morning still shows the page as it was
// the evening before, with yesterday called today. So when the page comes back to the front on another
// day, it is loaded again. Only a page with nothing typed on it asks for this, and an open box is left
// alone, because a count can stand typed in it. So is a page that a person taps on while it asks the
// server: the booking or the box they tapped is on its way by then, and would be lost.

// Says whether the site works, and nothing else (config/health.py).
const HEALTH = "/health/";

export function isAnotherDay(opened, now) {
  return opened.toDateString() !== now.toDateString();
}

if (typeof document !== "undefined") {
  const opened = new Date();
  let isAsking = false;
  let isTapped = false;

  document.addEventListener("click", ({ target }) => {
    isTapped ||= target.closest("a, button") !== null;
  });

  async function look() {
    if (
      isAsking ||
      document.hidden ||
      !isAnotherDay(opened, new Date()) ||
      document.querySelector("dialog[open]")
    ) {
      return;
    }
    isAsking = true;
    isTapped = false;
    try {
      // First whether the server answers. With no signal an old list is better than an error page.
      const answer = await fetch(HEALTH, { cache: "no-store" });
      if (answer.ok && !isTapped && !document.querySelector("dialog[open]")) {
        window.location.reload();
      }
    } catch {
      // The next time it comes to the front.
    } finally {
      isAsking = false;
    }
  }

  document.addEventListener("visibilitychange", look);
  // Brought back by Back, and a window of a laptop that was never hidden.
  window.addEventListener("pageshow", look);
  window.addEventListener("focus", look);
}
