// What is measured on the page that is open now (docs/DESIGN.md, Accessibility). The browser test
// runs it in Chrome's engine at each width, light and dark (tests/e2e/test_every_page.py). Each
// finding is one line: the rule, the element, and what was measured.

// Contrast (WCAG 1.4.3 and 1.4.11): normal text, large text, and the edge of a box.
export const NORMAL_TEXT = 4.5;
export const LARGE_TEXT = 3;
export const BOX_EDGE = 3;

// Where a finger may land, from the middle of a control, in pixels. Every point is inside a circle
// 44 pixels wide, our smallest tap (--tap-min), so a control that all of them reach is big enough.
// The straight ones stand past 21.5, half of 43, so a control of 43 pixels fails. Closer to 22 they
// would miss a control of 44 that stands on a part of a pixel. It counts where a tap lands, not how
// big the control looks.
export const REACH = [
  [0, 0],
  [21.6, 0],
  [-21.6, 0],
  [0, 21.6],
  [0, -21.6],
  [15, 15],
  [15, -15],
  [-15, 15],
  [-15, -15],
];

// The one control that may be narrower (docs/DESIGN.md, Accessibility): a day of the calendar, on a
// phone too narrow for seven of 44 pixels side by side. It is still 44 high, and at least this far to
// each side of its middle.
const DAY = ".calendar__day";
const SEVEN_FIT = 350;
const DAY_REACH = 19;

// The points a tap on this control must reach, at this width of the window.
export function reachOf(isDay, width) {
  if (!isDay || width >= SEVEN_FIT) {
    return REACH;
  }
  return REACH.map(([right, down]) => [
    Math.max(-DAY_REACH, Math.min(DAY_REACH, right)),
    down,
  ]);
}

// The only texts let through with less contrast (docs/DESIGN.md, Accessibility): the past days on an
// item's box, and the days of another month on the calendar. They are faded on purpose, say nothing
// anyone acts on, and are not read out.
const FADED_DAY = ":is(.days__one--past, .calendar__outside)[aria-hidden='true']";

const WHITE = [255, 255, 255, 1];

// Large text is 24 pixels, or 18.66 when it is bold (WCAG says 18 and 14 points).
export function contrastNeeded(size, weight) {
  return size >= 24 || (size >= 18.66 && weight >= 700) ? LARGE_TEXT : NORMAL_TEXT;
}

function linear(value) {
  const share = value / 255;
  return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
}

function luminance([red, green, blue]) {
  return 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);
}

// The contrast of two solid colours, from 1 (the same) to 21 (black on white).
export function ratio(one, other) {
  const [light, dark] = [luminance(one), luminance(other)].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}

// A colour with its own alpha, painted over a solid one.
export function over(top, under) {
  return [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
}

// Layers, listed from the top one down, painted over a solid one.
export function flatten(layers, base) {
  return layers.reduceRight((under, top) => over(top, under), base);
}

// Whether the pieces of one text stand on more than one line. Pieces of one line may differ by a
// pixel or two: the rupee sign may come from another font.
export function breaks([first, ...others]) {
  return others.some((piece) => piece.top > first.top + first.height / 2);
}

// Everything below needs a browser.

let canvas = null;

// Any colour a stylesheet can hold, as [red, green, blue, alpha], read back from a canvas, so every
// way to write a colour reads the same. Null for no colour.
function colourOf(text) {
  if (!text || text === "none" || text === "transparent") {
    return null;
  }
  canvas ??= document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  canvas.clearRect(0, 0, 1, 1);
  canvas.fillStyle = "#000";
  canvas.fillStyle = text;
  canvas.fillRect(0, 0, 1, 1);
  const [red, green, blue, alpha] = canvas.getImageData(0, 0, 1, 1).data;
  return [red, green, blue, alpha / 255];
}

const COLOURS = /(?:rgba?|hsla?|hwb|color|oklch|oklab|lab|lch)\([^()]*\)|#[0-9a-f]{3,8}\b/gi;

function gradientColours(image) {
  return image.includes("gradient") ? (image.match(COLOURS) ?? []).map(colourOf) : [];
}

// The solid colours that may be behind an element: one, or one for each colour of a gradient.
function backdrops(element) {
  const layers = [];
  for (let node = element; node; node = node.parentElement) {
    const style = getComputedStyle(node);
    const own = colourOf(style.backgroundColor);
    const stops = gradientColours(style.backgroundImage);
    if (stops.length) {
      const under = node.parentElement ? backdrops(node.parentElement) : [WHITE];
      const bases = under.map((colour) => (own ? over(own, colour) : colour));
      return stops.flatMap((stop) => bases.map((base) => flatten(layers, over(stop, base))));
    }
    if (own) {
      layers.push(own);
      if (own[3] === 1) {
        break;
      }
    }
  }
  return [flatten(layers, WHITE)];
}

// The contrast of words in this colour, with their opacity, over a solid colour.
function contrastOf(colour, opacity, behind) {
  const [red, green, blue, alpha] = colourOf(colour) ?? [0, 0, 0, 0];
  return ratio(over([red, green, blue, alpha * opacity], behind), behind);
}

function opacityOf(element) {
  let opacity = 1;
  for (let node = element; node; node = node.parentElement) {
    opacity *= Number(getComputedStyle(node).opacity);
  }
  return opacity;
}

// Whether the browser shows the element: what stands in a closed <details> has a size, and is not
// shown.
function shown(element) {
  const { width, height } = element.getBoundingClientRect();
  return (
    width > 0 &&
    height > 0 &&
    element.checkVisibility({ visibilityProperty: true, contentVisibilityAuto: true })
  );
}

const isOff = (element) => element.closest(":disabled, [aria-disabled='true']") !== null;

// An element as a person would look for it: its tag, id, first class and words.
function named(element) {
  const words = (element.getAttribute("aria-label") ?? element.textContent)
    .trim()
    .replace(/\s+/g, " ")
    .slice(0, 40);
  const id = element.id ? `#${element.id}` : "";
  const firstClass = element.classList.length ? `.${element.classList[0]}` : "";
  return `${element.tagName.toLowerCase()}${id}${firstClass} "${words}"`;
}

// Every shown piece of text with words in it, with the element that holds it.
function* shownTexts() {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const text = walker.currentNode;
    if (text.textContent.trim() && shown(text.parentElement)) {
      yield [text, text.parentElement];
    }
  }
}

function textFindings() {
  const findings = [];
  const holders = new Set([...shownTexts()].map(([, holder]) => holder));
  for (const holder of holders) {
    if (isOff(holder) || holder.matches(FADED_DAY)) {
      continue;
    }
    const style = getComputedStyle(holder);
    const size = parseFloat(style.fontSize);
    const needed = contrastNeeded(size, Number(style.fontWeight));
    for (const behind of backdrops(holder)) {
      const seen = contrastOf(style.color, opacityOf(holder), behind);
      if (seen < needed) {
        findings.push(`text contrast: ${named(holder)} ${seen.toFixed(2)}, needs ${needed}`);
      }
    }
  }
  return findings;
}

// Whether an edge is drawn. Without one, the browser still gives it a colour: that of the words.
function hasEdge(element) {
  const { borderTopWidth, borderTopStyle } = getComputedStyle(element);
  return parseFloat(borderTopWidth) > 0 && borderTopStyle !== "none";
}

// The edge of each box, what is typed or picked in it, and its example text. An empty box is
// measured for typed words too, because somebody will type there. A radio or a tick box is drawn by
// the browser or stands on a label of ours, whose words are measured as text.
function boxFindings() {
  const findings = [];
  const boxes = "input:not([type=hidden], [type=checkbox], [type=radio]), select, textarea";
  for (const box of document.querySelectorAll(boxes)) {
    if (!shown(box) || isOff(box) || opacityOf(box) === 0) {
      continue;
    }
    const style = getComputedStyle(box);
    const fill = backdrops(box)[0];
    // A number between its two buttons has one edge around all three, drawn by their group.
    const group = box.parentElement.closest("[role='group']");
    const framed = !hasEdge(box) && group && hasEdge(group) ? group : box;
    const around = backdrops(framed.parentElement)[0];
    const colour = hasEdge(framed) ? colourOf(getComputedStyle(framed).borderTopColor) : null;
    const edge = over(colour ?? [0, 0, 0, 0], fill);
    const best = Math.max(ratio(edge, around), ratio(fill, around));
    if (best < BOX_EDGE) {
      findings.push(`box edge: ${named(box)} ${best.toFixed(2)}, needs ${BOX_EDGE}`);
    }
    const needed = contrastNeeded(parseFloat(style.fontSize), Number(style.fontWeight));
    const typed = contrastOf(style.color, opacityOf(box), fill);
    if (typed < needed) {
      findings.push(`typed text contrast: ${named(box)} ${typed.toFixed(2)}, needs ${needed}`);
    }
    if (box.placeholder?.trim() && !box.value) {
      const example = getComputedStyle(box, "::placeholder");
      const seen = contrastOf(example.color, Number(example.opacity), fill);
      if (seen < NORMAL_TEXT) {
        findings.push(`example text contrast: ${named(box)} ${seen.toFixed(2)}`);
      }
    }
  }
  return findings;
}

// Whether a tap that lands on `hit` works the control: on itself, on what is in it, or on its label.
function reaches(control, hit) {
  const parts = [control, ...(control.labels ?? [])];
  return hit !== null && parts.some((part) => part.contains(hit));
}

// The way past the menu is 1 pixel until the keyboard reaches it, so no finger ever looks for it.
const isForTheKeyboard = (control) => control.matches(".skip-link:not(:focus)");

// Controls that a tap 44 pixels wide does not hit. While a box or a menu is open over the page, only
// its own controls count: it covers some of the others until it closes.
function tapFindings() {
  const findings = [];
  const controls =
    "a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex='0']";
  const menu = [...document.querySelectorAll(".menu-panel")].find(shown);
  const inReach = document.querySelector("dialog:modal") ?? menu ?? document;
  for (const control of inReach.querySelectorAll(controls)) {
    if (!shown(control) || isOff(control) || isForTheKeyboard(control)) {
      continue;
    }
    control.scrollIntoView({ block: "center", inline: "center" });
    const { left, top, width, height } = control.getBoundingClientRect();
    const missed = [];
    for (const [right, down] of reachOf(control.matches(DAY), window.innerWidth)) {
      const hit = document.elementFromPoint(left + width / 2 + right, top + height / 2 + down);
      if (!reaches(control, hit)) {
        missed.push(`${right},${down} on ${hit ? named(hit) : "nothing"}`);
      }
    }
    if (missed.length) {
      const size = `${Math.round(width)} by ${Math.round(height)}`;
      findings.push(`tap under 44 pixels: ${named(control)} ${size}, missed ${missed.join("; ")}`);
    }
  }
  window.scrollTo(0, 0);
  return findings;
}

// A page, or an open box, that scrolls sideways (WCAG 1.4.10), with what sticks out of it.
function widthFindings() {
  const findings = [];
  for (const place of [document.documentElement, ...document.querySelectorAll("dialog[open]")]) {
    const past = place.scrollWidth - place.clientWidth;
    if (past > 0) {
      const edge = place.getBoundingClientRect().left + place.clientWidth;
      const sticking = [...place.querySelectorAll("body *")]
        .filter((element) => shown(element) && element.getBoundingClientRect().right > edge + 0.5)
        .slice(0, 3)
        .map(named);
      findings.push(`sideways scroll: ${past} pixels, from ${sticking.join(", ")}`);
    }
  }
  return findings;
}

// Figures and the words of a button stay on one line, and a figure stays inside its tile.
function lineFindings() {
  const findings = [];
  for (const [text, holder] of shownTexts()) {
    const isFigure = /\d/.test(text.textContent) && holder.closest(".num, .stat__value") !== null;
    if (!isFigure && !holder.closest(".btn")) {
      continue;
    }
    const range = document.createRange();
    range.selectNodeContents(text);
    const pieces = [...range.getClientRects()].filter((piece) => piece.width > 0);
    if (pieces.length && breaks(pieces)) {
      findings.push(`${isFigure ? "figure" : "button's words"} on two lines: ${named(holder)}`);
    }
    const tile = isFigure && holder.closest(".stat")?.getBoundingClientRect();
    if (tile && pieces.some((piece) => piece.left < tile.left || piece.right > tile.right)) {
      findings.push(`figure past the edge of its tile: ${named(holder)}`);
    }
  }
  return findings;
}

// An id that two elements have. A label names the first one only, so the second box would have no
// name for a screen reader. What is closed or hidden counts too.
function idFindings() {
  const withIds = [...document.querySelectorAll("[id]")];
  const twice = Map.groupBy(withIds, (element) => element.id);
  return [...twice.values()]
    .filter((elements) => elements.length > 1)
    .map((elements) => `id used ${elements.length} times: ${elements.map(named).join("; ")}`);
}

const nextFrame = () => new Promise(requestAnimationFrame);

// Waits until nothing on the page changes any more, like a box that slides in or the colours after
// a change to dark, so nothing is measured half-way. One change can start the next: a colour goes
// from each element to those in it. At most 2 seconds, so a change that is held never stops the
// test. A ring that turns for ever is not waited for.
async function settled() {
  const latest = performance.now() + 2000;
  const isEnding = (change) => change.effect.getComputedTiming().endTime !== Infinity;
  do {
    await nextFrame();
    await nextFrame();
  } while (document.getAnimations().some(isEnding) && performance.now() < latest);
}

// Every finding on the page that is open now, at the width it has now. A box with the keyboard shows
// the focus ring in place of its edge, so every box is measured without it. The browser gives the
// keyboard to a box with autofocus just before it first draws the page, so that comes first.
export async function findings() {
  await nextFrame();
  document.activeElement?.blur();
  await settled();
  return [
    ...textFindings(),
    ...boxFindings(),
    ...tapFindings(),
    ...widthFindings(),
    ...lineFindings(),
    ...idFindings(),
  ];
}
