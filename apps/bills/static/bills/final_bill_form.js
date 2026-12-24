// The form of the final bill (docs/DESIGN.md, Final bill). The server adds it up again while a person
// types, and says itself which box is wrong. So the red words that a refused send left beside a box go
// as soon as somebody types in it: they are about what stood there before.

if (typeof document !== "undefined") {
  document.addEventListener("input", ({ target }) => {
    if (target.closest("#final-bill") && target.hasAttribute("aria-invalid")) {
      target.removeAttribute("aria-invalid");
      target.removeAttribute("aria-describedby");
      document.getElementById(`${target.id}_error`)?.remove();
    }
  });
}
