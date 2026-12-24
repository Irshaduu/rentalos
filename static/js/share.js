// Send it, Copy it (docs/SCREENS.md, Users) and Share a place: the words of the page, through the
// device's own share list, where WhatsApp is, or copied to paste anywhere. Each button ships hidden
// and shows only where the browser can do its work: many laptops have no share list, and copying
// needs https. The words come from the page, so they can be translated.

// Which ways this browser can go. "either" is one button that shares, or copies where nothing can
// share.
export function waysOut(browser) {
  const share = typeof browser.share === "function";
  const copy = typeof browser.clipboard?.writeText === "function";
  return { share, copy, either: share || copy };
}

if (typeof document !== "undefined") {
  const can = waysOut(navigator);

  function showButtons() {
    for (const button of document.querySelectorAll("[data-share]")) {
      button.hidden = !can[button.dataset.share];
    }
  }

  document.addEventListener("click", async ({ target }) => {
    const button = target.closest("[data-share]");
    if (!button) {
      return;
    }
    const { share: way, shareText: text, done, failed } = button.dataset;
    const said = button.parentElement.querySelector("[data-share-said]");
    try {
      if (way === "share" || (way === "either" && can.share)) {
        await navigator.share({ text });
      } else {
        await navigator.clipboard.writeText(text);
        said.textContent = done;
      }
    } catch (error) {
      // The person closed the share list: nothing went wrong.
      if (error.name !== "AbortError") {
        said.textContent = failed;
      }
    }
  });

  document.addEventListener("htmx:after:swap", showButtons);
  showButtons();
}
