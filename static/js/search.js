// The clear button of a list's search (templates/components/search.html). It is a link to the whole
// list, so it works with no script. With one, the box is emptied in place and keeps the keyboard,
// and the list hears it like a typed change.
//
// A chip, and a day of the calendar on Availability, are links that keep the search. The server
// writes it into them with its answer, which comes a moment after the typing. So a tap before that
// takes what stands in the box right now.

// The address of a link of the list, with what is typed as its search.
export function withSearch(address, typed) {
  const url = new URL(address);
  if (typed.trim()) {
    url.searchParams.set("q", typed);
  } else {
    url.searchParams.delete("q");
  }
  return url.href;
}

if (typeof document !== "undefined") {
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a.chips__one, .calendar a");
    const typed = document.querySelector("#find .search__input");
    if (link && typed) {
      link.href = withSearch(link.href, typed.value);
    }
  });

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
}
