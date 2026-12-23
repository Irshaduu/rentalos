// The menus of the frame (templates/app.html): the account, and More on a phone. Each is a
// <details>, so it opens and closes with no script. This closes an open one with a tap beside it,
// or with Escape, as a person expects of a menu.

// The open menus a tap outside them should close.
export function leftBehind(openMenus, tapped) {
  return [...openMenus].filter((menu) => !menu.contains(tapped));
}

if (typeof document !== "undefined") {
  const openMenus = () => document.querySelectorAll(".account[open], .more[open]");

  document.addEventListener("click", ({ target }) => {
    for (const menu of leftBehind(openMenus(), target)) {
      menu.open = false;
    }
  });

  document.addEventListener("keydown", (event) => {
    // An open box has Escape for itself.
    if (event.key !== "Escape" || document.querySelector("dialog[open]")) {
      return;
    }
    for (const menu of openMenus()) {
      const hadTheKeyboard = menu.contains(document.activeElement);
      menu.open = false;
      if (hadTheKeyboard) {
        menu.querySelector("summary").focus();
      }
    }
  });
}
