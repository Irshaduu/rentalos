// The lab pages only: never used by the app. The colour switch, the colour
// swatches and their contrast, the boxes, the info notes and the search's
// clear button, so each component can be tried by hand. The app's own
// modules take over each of these jobs when a screen first needs them.

const root = document.documentElement;

// Contrast, as WCAG 2.2 works it out, from the colours the browser shows.
function channels(colour) {
  return colour.match(/[\d.]+/g).slice(0, 3).map(Number);
}

function luminance(colour) {
  const [r, g, b] = channels(colour).map((value) => {
    const v = value / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(one, two) {
  const [light, dark] = [luminance(one), luminance(two)].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}

function paintSwatches() {
  for (const chip of document.querySelectorAll("[data-lab-token]")) {
    chip.style.background = `var(${chip.dataset.labToken})`;
  }
}

// A colour for words is shown as words; a colour for an edge or the focus
// ring is shown as a thick edge around plain words.
function measureContrast() {
  for (const row of document.querySelectorAll("[data-lab-text]")) {
    const sample = row.querySelector(".lab-pair__sample");
    const edge = row.dataset.labKind === "edge";
    sample.style.color = edge ? "var(--color-text)" : `var(${row.dataset.labText})`;
    sample.style.borderColor = edge ? `var(${row.dataset.labText})` : "";
    sample.style.background = `var(${row.dataset.labOn})`;
    const style = getComputedStyle(sample);
    const ratio = contrast(edge ? style.borderTopColor : style.color, style.backgroundColor);
    const needs = Number(row.dataset.labNeeds);
    row.querySelector(".lab-pair__ratio").textContent = `${ratio.toFixed(2)} to 1`;
    row.querySelector(".lab-pair__result").textContent = ratio >= needs ? "Passes" : "Too low";
  }
}

// Device, light or dark, for this tab only.
for (const button of document.querySelectorAll("[data-lab-pick]")) {
  button.addEventListener("click", () => {
    const scheme = button.dataset.labPick;
    if (scheme === "device") {
      delete root.dataset.labScheme;
    } else {
      root.dataset.labScheme = scheme;
    }
    for (const other of document.querySelectorAll("[data-lab-pick]")) {
      other.setAttribute("aria-pressed", String(other === button));
    }
    measureContrast();
  });
}

matchMedia("(prefers-color-scheme: dark)").addEventListener("change", measureContrast);

// The frame's open page: one with its own tab, or one under More, so both
// ways a tab is lit can be seen.
for (const button of document.querySelectorAll("[data-lab-page]")) {
  button.addEventListener("click", () => {
    const address = `#${button.dataset.labPage}`;
    for (const link of document.querySelectorAll(".nav__link, .tabbar__tab, .menu__link")) {
      if (link.getAttribute("href") === address) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    }
    document.querySelector(".topbar__title").textContent = button.dataset.labTitle;
    for (const other of document.querySelectorAll("[data-lab-page]")) {
      other.setAttribute("aria-pressed", String(other === button));
    }
  });
}

// The boxes: a button opens its dialog; its close button, or a tap on the
// shade beside it, closes it.
function onTheShade(dialog, event) {
  const box = dialog.getBoundingClientRect();
  return (
    event.clientX < box.left ||
    event.clientX > box.right ||
    event.clientY < box.top ||
    event.clientY > box.bottom
  );
}

document.addEventListener("click", (event) => {
  const opener = event.target.closest("[data-lab-open]");
  if (opener) {
    document.getElementById(opener.dataset.labOpen).showModal();
  }
  if (event.target.closest("[data-lab-close]")) {
    event.target.closest("dialog").close();
  }
  if (event.target.matches("dialog") && onTheShade(event.target, event)) {
    event.target.close();
  }

  // The info button shows or hides the note it controls.
  const info = event.target.closest(".info[aria-controls]");
  if (info) {
    const note = document.getElementById(info.getAttribute("aria-controls"));
    const open = info.getAttribute("aria-expanded") !== "true";
    info.setAttribute("aria-expanded", String(open));
    note.hidden = !open;
  }

  // The search's clear button empties the box and puts the cursor back.
  const clear = event.target.closest(".search__clear");
  if (clear) {
    const input = clear.parentElement.querySelector(".search__input");
    input.value = "";
    input.focus();
  }
});

// A lab form never leaves the page.
document.addEventListener("submit", (event) => event.preventDefault());

paintSwatches();
measureContrast();
