// One less, one more (templates/components/stepper.html): the buttons change the number in the box
// between them. They hold no rule: the server checks every number.

// The most one box takes (apps/core/pieces.py).
const MOST = 99999;

// The number after one step. Anything that is not a number counts as none, and none shows as an
// empty box, never as a 0 that must be typed over.
export function stepped(value, by) {
  const now = /^[0-9]+$/.test(value.trim()) ? Number(value) : 0;
  return String(Math.min(MOST, Math.max(0, now + by)) || "");
}

if (typeof document !== "undefined") {
  document.addEventListener("click", ({ target }) => {
    const button = target.closest("[data-step]");
    if (!button) {
      return;
    }
    const input = button.closest(".stepper").querySelector("input");
    input.value = stepped(input.value, Number(button.dataset.step));
    // The page hears it like a typed number.
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
