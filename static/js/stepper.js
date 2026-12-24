// One less, one more (templates/components/stepper.html): the buttons change the number in the box
// between them. They hold no rule: the server checks every number.

// The most one box takes (apps/core/pieces.py).
const MOST = 99999;

// The number after one step. Anything that is not a number counts as none, and none shows as an
// empty box, never as a 0 that must be typed over. Only where 0 is an answer, like a line that did
// not load, it shows as 0 (data-takes-zero on the box). `least` is where One less stops, like the
// pieces that have left already (data-least).
export function stepped(value, by, takesZero = false, least = 0) {
  const now = /^[0-9]+$/.test(value.trim()) ? Number(value) : 0;
  const next = Math.min(MOST, Math.max(least, now + by));
  return next || takesZero ? String(next) : "";
}

if (typeof document !== "undefined") {
  document.addEventListener("click", ({ target }) => {
    const button = target.closest("[data-step]");
    if (!button) {
      return;
    }
    const input = button.closest(".stepper").querySelector("input");
    const takesZero = input.hasAttribute("data-takes-zero");
    const least = Number(input.dataset.least ?? 0);
    input.value = stepped(input.value, Number(button.dataset.step), takesZero, least);
    // The page hears it like a typed number.
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
