// The clear button of a list's search (templates/components/search.html). It is a link to the whole
// list, so it works with no script. With one, the box is emptied in place and keeps the keyboard,
// and the list hears it like a typed change.

document.addEventListener("click", (event) => {
  const clear = event.target.closest(".search__clear");
  // A new tab is still a link's own work.
  if (!clear || event.ctrlKey || event.metaKey || event.shiftKey) {
    return;
  }
  event.preventDefault();
  const input = clear.closest(".search").querySelector("input");
  input.value = "";
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
});
