// The return check while a person counts (apps/godown/templates/godown/return_check.html): how many
// lines are counted, which one is still left, how many pieces are missing, and Save, which opens once
// every line is counted.
// It only shows: the server checks every count (apps/godown/forms.py). With no script, Save is open
// from the start, and the server says which line is not counted.

const PIECES = /^[0-9]+$/;

// What a line still waits for: its way, how many came back, how many of those are broken, or nothing.
// A number that cannot be right counts too, so Save is open and the server says why.
export function waitsFor(way, back, broken) {
  if (way !== "differs") {
    return way === "all" ? "" : "way";
  }
  if (back.trim() === "") {
    return "back";
  }
  return broken.trim() === "" ? "broken" : "";
}

export function isCounted(way, back, broken) {
  return waitsFor(way, back, broken) === "";
}

// How many pieces of a line did not come back. 0 as long as nobody can say.
export function missingOf(sent, back) {
  return PIECES.test(back.trim()) ? Math.max(sent - Number(back), 0) : 0;
}

// The two boxes of a line for its numbers: came back, and of those broken.
const numbersOf = (line) => [...line.querySelectorAll(".stepper input")];

function answersOf(line) {
  const way = line.querySelector("input[type=radio]:checked")?.value ?? "";
  return [way, ...numbersOf(line).map((box) => box.value)];
}

function look(line) {
  const [way, back, broken] = answersOf(line);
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
  const left = lines.filter((line) => !look(line));
  form.querySelector("[data-counted]").textContent = lines.length - left.length;
  form.querySelector("[data-tally]").hidden = false;
  form.querySelector("button[type=submit]").disabled = left.length > 0;
  // A line with its first number typed looks counted, so it says itself that the second one is empty.
  for (const line of lines) {
    line.querySelector("[data-asks-broken]").hidden = waitsFor(...answersOf(line)) !== "broken";
  }
  sayWhichIsLeft(form, left[0]);
}

// The first line that is not counted yet, with the way to it: on a long sheet nobody finds it.
function sayWhichIsLeft(form, line) {
  const link = form.querySelector("[data-left]");
  link.hidden = !line;
  form.querySelector("[data-what-to-do]").hidden = Boolean(line);
  if (line) {
    link.querySelector("b").textContent = line.querySelector("legend").textContent;
    link.href = `#${boxLeftOn(line).id}`;
  }
}

function boxLeftOn(line) {
  const [back, broken] = numbersOf(line);
  return { back, broken }[waitsFor(...answersOf(line))] ?? line.querySelector("input[type=radio]");
}

// The browser alone would put the box right under the top bar, with its item behind the bar. On a very
// small phone the card is higher than the room between the bars. Then the box itself counts.
function goTo(box) {
  box.focus({ preventScroll: true });
  box.closest(".count").scrollIntoView({ block: "center" });
  box.scrollIntoView({ block: "nearest" });
}

if (typeof document !== "undefined") {
  const start = () => {
    const form = document.getElementById("return-check");
    if (form) {
      tally(form);
    }
  };
  document.addEventListener("input", start);
  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-left]");
    if (link) {
      event.preventDefault();
      goTo(document.getElementById(link.hash.slice(1)));
    }
  });
  // A refused count comes back in its place.
  document.addEventListener("htmx:after:swap", start);
  // Shown again from the browser's memory, with the boxes as they were.
  window.addEventListener("pageshow", start);
  start();
}
