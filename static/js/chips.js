// A row of chips that filters a list (templates/components/chips.html). On a phone the row is wider
// than the screen, so the lit chip can stand out of sight. This brings it into view, and only the
// row scrolls, never the page.

// Where the row scrolls to, so its lit chip shows whole, moving as little as it can. All four are
// pixels along the row.
export function scrollToShow(chipStart, chipWidth, rowScroll, rowWidth) {
  if (chipStart < rowScroll || chipWidth > rowWidth) {
    return chipStart;
  }
  return Math.max(rowScroll, chipStart + chipWidth - rowWidth);
}

function showTheLitChip() {
  const row = document.querySelector(".chips");
  const chip = row?.querySelector('[aria-current="true"]');
  if (!chip) {
    return;
  }
  const chipBox = chip.getBoundingClientRect();
  const start = chipBox.left - row.getBoundingClientRect().left + row.scrollLeft;
  row.scrollLeft = scrollToShow(start, chipBox.width, row.scrollLeft, row.clientWidth);
}

if (typeof document !== "undefined") {
  showTheLitChip();
  // A search as it is typed puts new chips in the place of the old ones.
  document.addEventListener("htmx:after:settle", showTheLitChip);
}
