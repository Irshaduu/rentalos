// A button that fills a box with a usual answer, like the whole rent of a booking. The amount comes
// from the server: nothing is worked out here, and the person still saves it.
//
//   <button type="button" data-fill="id_amount" data-fill-with="4500">The whole rent</button>

document.addEventListener("click", ({ target }) => {
  const button = target.closest("[data-fill]");
  if (!button) {
    return;
  }
  const box = document.getElementById(button.dataset.fill);
  box.value = button.dataset.fillWith;
  // The page hears it like a typed number.
  box.dispatchEvent(new Event("input", { bubbles: true }));
});
