// A photo from the phone (ADR-0022, STOCK-17): made smaller before it is sent, so it goes through on
// a weak signal. It only helps: the server checks the photo and makes it again in its own sizes, and
// a whole photo from a page with no script works too.
//
// It works on any file box with data-photo, in a page or in a box that came later. On a new item the
// photo shows beside its button at once, and is sent with the item. On a saved item the form has
// data-photo-now, and a chosen photo is sent straight away. A form never goes while its photo is
// still being made smaller: the send waits, with its button busy, and then goes by itself.
//
// The small copy is drawn on a <canvas>. So no address made in the browser (blob:) is needed, and the
// strict rules for pictures (CSP) stay as they are.

// The longest side of what is sent, in pixels. The server keeps 1200 at most.
export const LONGEST = 1600;
// The longest side of what shows beside the button.
const SHOWN = 192;
const QUALITY = 0.85;

// The size of a picture inside a square with this side. It never grows.
export function fitted(width, height, side) {
  const scale = Math.min(1, side / Math.max(width, height));
  return [width, height].map((length) => Math.max(1, Math.round(length * scale)));
}

// Whether a photo chosen before belongs in this form too. A refused form comes back with an empty
// file box, because no server can fill one; the form of the next item has another address.
export function comesBack(before, address) {
  return before !== null && before.address === address;
}

// Everything below needs a browser.

// Whether this browser turns a photo as its camera was held. An iPhone that stays at iOS 15 does not,
// and has no AbortSignal.timeout() either. So there the whole photo goes, and the server turns it.
function turnsPhotos() {
  return "timeout" in AbortSignal;
}

function draw(canvas, picture, side) {
  [canvas.width, canvas.height] = fitted(picture.width, picture.height, side);
  const context = canvas.getContext("2d");
  // A JPEG has no clear parts. They turn white, not black.
  context.fillStyle = "white";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(picture, 0, 0, canvas.width, canvas.height);
  return canvas;
}

// The photo as the file to send, a small JPEG, and the picture it was drawn from. It fails for a file
// that this browser cannot show as a picture.
async function smaller(file) {
  // It comes the right way up without being asked. Chrome 111 and older refuse the word for it.
  const picture = await createImageBitmap(file);
  const canvas = draw(document.createElement("canvas"), picture, LONGEST);
  picture.close();
  if (!turnsPhotos()) {
    return { file, picture: canvas };
  }
  const jpeg = await new Promise((done) => canvas.toBlob(done, "image/jpeg", QUALITY));
  if (!jpeg) {
    throw new Error("This browser made no JPEG.");
  }
  return { file: new File([jpeg], "photo.jpg", { type: "image/jpeg" }), picture: canvas };
}

function put(input, file) {
  const files = new DataTransfer();
  files.items.add(file);
  input.files = files.files;
}

function startPhotos() {
  // The photo of the new item being typed: its form's address, the file and the picture.
  let last = null;
  // The forms whose photo is being made smaller now, each with the send that waits for it, if one
  // does: `held`, with the tapped button.
  const making = new WeakMap();

  // Shows the photo beside its button, or the button as it was before one was chosen.
  function show(form, picture) {
    for (const part of form.querySelectorAll("[data-photo-before]")) {
      part.hidden = picture !== null;
    }
    for (const part of form.querySelectorAll("[data-photo-after]")) {
      part.hidden = picture === null;
      if (picture && part instanceof HTMLCanvasElement) {
        draw(part, picture, SHOWN);
      }
    }
  }

  function sayProblem(form, isProblem) {
    form.querySelector("[data-photo-lost]")?.remove();
    // On a saved item it stands under the form, so it is found by its box's id.
    const input = form.querySelector("[data-photo]");
    const problem = document.getElementById(`${input.id}_error`);
    problem.hidden = !isProblem;
    if (isProblem) {
      problem.querySelector("span").textContent = problem.dataset.photoProblem;
    }
  }

  // Marks the form's next send as one that waits for its photo, and its button as busy.
  function hold(work, button) {
    if (!work.held) {
      work.held = { button };
      button?.setAttribute("aria-busy", "true");
    }
  }

  async function choose(input) {
    const { form } = input;
    const [file] = input.files;
    const now = "photoNow" in form.dataset;
    // The photo chosen before is not the one to send any more.
    last = null;
    const work = { held: making.get(form)?.held };
    making.set(form, work);
    if (now && file) {
      // What was said of the photo before is not true of this one.
      form.closest("dialog, main").querySelector(".notice--success")?.remove();
      hold(work, form.querySelector("[type=submit]"));
    }
    const made = file ? await smaller(file).catch(() => null) : null;
    // Another one was chosen meanwhile. A send that waits goes with that one.
    if (making.get(form) !== work) {
      return;
    }
    making.delete(form);
    work.held?.button?.removeAttribute("aria-busy");
    // The box was closed, or shows something else: the person took it back, so nothing goes.
    if (!form.isConnected || form.closest("dialog:not([open])")) {
      return;
    }
    delete form.dataset.photoReady;
    sayProblem(form, Boolean(file) && !made);
    if (!made) {
      show(form, null);
      if (file) {
        input.value = "";
        if (work.held) {
          // The tapped button may be far under it.
          document.getElementById(`${input.id}_error`).scrollIntoView({ block: "center" });
        }
        return;
      }
    } else {
      put(input, made.file);
      if (now) {
        // When it does not go, like with no internet, the button stays to send it again.
        form.dataset.photoReady = "";
      } else {
        last = { address: form.getAttribute("action"), ...made };
        show(form, made.picture);
      }
    }
    if (work.held) {
      form.requestSubmit(work.held.button);
    }
  }

  document.addEventListener("change", ({ target }) => {
    if (target instanceof HTMLInputElement && "photo" in target.dataset) {
      choose(target);
    }
  });

  // A Save tapped while the photo is being made smaller waits for it, or the whole file would go.
  // Caught on the window, so it comes before busy.js and htmx.
  window.addEventListener(
    "submit",
    (event) => {
      const work = making.get(event.target);
      if (work) {
        event.preventDefault();
        event.stopPropagation();
        hold(work, event.submitter);
      }
    },
    true,
  );

  // A form that was refused for another reason, like a name already taken, gets its photo back.
  document.addEventListener("htmx:after:swap", () => {
    const lost = document.querySelector("[data-photo-lost]");
    const form = lost?.closest("form");
    if (form && comesBack(last, form.getAttribute("action"))) {
      put(form.querySelector("[data-photo]"), last.file);
      show(form, last.picture);
      lost.remove();
    }
  });
}

if (typeof document !== "undefined") {
  startPhotos();
}
