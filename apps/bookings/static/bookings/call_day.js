// When to call again (templates/bookings/follow_up_box.html): a usual day, or a day that is typed.
// Only one of the two is ever sent, and it is the last one the person chose. The server refuses
// two answers itself, for a page with no script.

document.addEventListener("input", ({ target }) => {
  const choice = target.closest("[data-one-day]");
  if (!choice) {
    return;
  }
  if (target.type === "radio") {
    const day = choice.querySelector('[type="date"]');
    day.value = "";
    // Safari's engine looks whether the box is right before it has emptied it, finds half a day
    // there, and then stops the form without a word. This makes it look again.
    day.setCustomValidity("");
  } else if (target.value) {
    for (const usual of choice.querySelectorAll('[type="radio"]')) {
      usual.checked = false;
    }
  }
});
