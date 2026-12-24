// What a person types in a long form stays on this device until it is saved (GODOWN-14), so a lost
// signal, a closed page or an empty battery loses nothing. It never sends anything: the person does.
//
//   <form data-draft="return-check-<the booking's key>" data-draft-of="<what it was typed about>">
//
// data-draft names the draft, with a key and never a name, because it stays readable on the device.
// data-draft-of says what the form was about when it was typed: a draft about something else, like a
// count that was saved since, is thrown away and never filled in. A box whose name is not on the page
// any more is left out too. The draft goes when the answer has the header Draft-Saved, which the view
// sets once it saved the form. With a refused form it is kept as the page shows it then.

const PREFIX = "draft:";

// Only what a person typed or picked, by the name of its box. A hidden box is the page's own.
export function typedIn(boxes) {
  const typed = {};
  for (const { name, type, value, checked } of boxes) {
    if (!name || ["hidden", "submit", "button"].includes(type)) {
      continue;
    }
    if (type === "radio" || type === "checkbox" ? checked : value !== "") {
      typed[name] = value;
    }
  }
  return typed;
}

// What a kept text says for this form: the value of each box by its name. Nothing when it is about
// something else, or when it cannot be read.
export function readDraft(text, about) {
  try {
    const draft = JSON.parse(text);
    return draft?.of === about ? (draft.typed ?? {}) : {};
  } catch {
    return {};
  }
}

// Puts the kept values into the boxes. Answers with whether it filled any.
export function fillIn(boxes, typed) {
  let filled = false;
  for (const box of boxes) {
    if (!Object.hasOwn(typed, box.name) || box.type === "hidden") {
      continue;
    }
    if (box.type === "radio" || box.type === "checkbox") {
      if (box.value === typed[box.name]) {
        box.checked = true;
        filled = true;
      }
    } else {
      box.value = typed[box.name];
      filled = true;
    }
  }
  return filled;
}

// A browser can refuse to keep anything, like in a private window. The form then works as any other.
function onTheDevice(act) {
  try {
    return act(window.localStorage);
  } catch {
    return null;
  }
}

function keep(form) {
  const name = PREFIX + form.dataset.draft;
  const typed = typedIn(form.elements);
  const text = JSON.stringify({ of: form.dataset.draftOf, typed });
  onTheDevice((kept) =>
    Object.keys(typed).length ? kept.setItem(name, text) : kept.removeItem(name),
  );
}

function bringBack(form) {
  const name = PREFIX + form.dataset.draft;
  const text = onTheDevice((kept) => kept.getItem(name));
  if (!text) {
    return;
  }
  const typed = readDraft(text, form.dataset.draftOf);
  if (!Object.keys(typed).length) {
    onTheDevice((kept) => kept.removeItem(name));
  } else if (fillIn(form.elements, typed)) {
    // The page hears it like typed ones.
    form.dispatchEvent(new Event("input", { bubbles: true }));
  }
}

if (typeof document !== "undefined") {
  const forms = () => document.querySelectorAll("form[data-draft]");

  document.addEventListener("input", ({ target }) => {
    const form = target.closest("form[data-draft]");
    if (form) {
      keep(form);
    }
  });

  document.addEventListener("htmx:after:request", ({ target, detail }) => {
    // Only the view that saved says so. Any other answer can mean that nothing was saved, like the
    // one that leads to the sign-in page.
    if (target.matches?.("form[data-draft]") && detail.ctx.response.headers.has("Draft-Saved")) {
      onTheDevice((kept) => kept.removeItem(PREFIX + target.dataset.draft));
    }
  });
  // A refused form came back, with what was typed in it, and maybe about something else now.
  document.addEventListener("htmx:after:swap", () => forms().forEach(keep));

  forms().forEach(bringBack);
}
