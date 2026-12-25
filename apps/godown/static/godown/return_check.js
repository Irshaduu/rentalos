// The return check while a person counts (apps/godown/templates/godown/return_check.html): how many
// lines are counted, how many pieces are missing, and Save, which opens once every line is counted.
// It only shows: the server checks every count (apps/godown/forms.py). With no script, Save is open
// from the start, and the server says which line is not counted.

const PIECES = /^[0-9]+$/;

// Whether a line has its answer: it is all back, or both its numbers are typed. A number that cannot
// be right counts too, so Save is open and the server says why.
export function isCounted(way, back, broken) {
  return way === "all" || (way === "differs" && back.trim() !== "" && broken.trim() !== "");
}

// How many pieces of a line did not come back. 0 as long as nobody can say.
export function missingOf(sent, back) {
  return PIECES.test(back.trim()) ? Math.max(sent - Number(back), 0) : 0;
}

function look(line) {
  const way = line.querySelector("input[type=radio]:checked")?.value ?? "";
  const [back, broken] = [...line.querySelectorAll(".stepper input")].map((box) => box.value);
  const missing = missingOf(Number(line.dataset.sent), back);
  const result = line.querySelector("[data-missing]");
  result.hidden = !missing;
  result.querySelector("b").textContent = missing.toLocaleString("en-IN");
  // A screen reader hears it from a part of its own, which was there before it had words.
  const said = line.querySelector("[data-missing-said]");
  const words = missing ? result.textContent : "";
  if (said.textContent !== words) {
    said.textContent = words;
  }
  return isCounted(way, back, broken);
}

function tally(form) {
  const lines = [...form.querySelectorAll(".count")];
  const counted = lines.map(look).filter(Boolean).length;
  form.querySelector("[data-counted]").textContent = counted;
  form.querySelector("[data-tally]").hidden = false;
  form.querySelector("button[type=submit]").disabled = counted < lines.length;
}

if (typeof document !== "undefined") {
  const start = () => {
    const form = document.getElementById("return-check");
    if (form) {
      tally(form);
    }
  };
  document.addEventListener("input", start);
  // A refused count comes back in its place.
  document.addEventListener("htmx:after:swap", start);
  // Shown again from the browser's memory, with the boxes as they were.
  window.addEventListener("pageshow", start);
  start();
}
