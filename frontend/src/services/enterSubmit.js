/*
  Enter (Windows) / Return (macOS) submits the form being filled in: it clicks the same primary button
  (Save, Add, Submit, Confirm …) a mouse would, so validation, saving and the success / error messages
  are exactly the same as clicking it.

  Which button
    In a dialog ([role=dialog], [role=alertdialog]) or a page form marked data-enter-scope: its one
    primary action, i.e. the button marked data-enter-default, else its only visible .btn-primary /
    type=submit button. Several primary buttons and none marked default = nothing happens (better than
    guessing the wrong action). A real <form> already submits on Enter by itself, so it is left alone.

  When Enter does NOT submit
    - in a multi-line text box (Enter adds a line; Ctrl/Cmd + Enter submits there),
    - in a search box (type=search), on buttons, check boxes, dropdowns and date pickers,
    - while a list or suggestions are open (aria-expanded=true), or while typing with an input method
      (composing Hindi / Chinese / Japanese text),
    - with Shift / Alt, inside data-enter="off", or when the field already handled Enter itself.

  Duplicate submissions
    A held-down key (auto-repeat) never submits twice, and a primary button clicked again within
    REPEAT_MS (double click, Enter + click) is ignored: installSubmitGuard. A button that is disabled
    while saving (disabled={busy}) is never clicked.
*/

export const REPEAT_MS = 800;

const SCOPE = '[data-enter-scope], [role="dialog"], [role="alertdialog"]';
const PRIMARY = 'button[data-enter-default], button[type="submit"], button.btn-primary';
// Inputs where Enter means "done typing": everything a person types a value into on one line.
const TEXT_TYPES = new Set(["", "text", "email", "tel", "number", "password", "url", "date", "datetime-local", "month", "time", "week"]);

const isVisible = (el) => Boolean(el.offsetParent || el.getClientRects?.().length) && !el.closest("[hidden]");

/** Is this element one where Enter should submit? (event: the keydown, for Ctrl/Cmd + Enter in text boxes) */
export function entersSubmit(el, event = {}) {
  if (!el || !el.tagName) return false;
  if (el.closest?.('[data-enter="off"]')) return false;
  if (el.isContentEditable) return false;
  if (el.getAttribute?.("aria-expanded") === "true") return false; // a list or suggestions are open
  const tag = el.tagName.toLowerCase();
  if (tag === "textarea") return Boolean(event.ctrlKey || event.metaKey);
  if (tag !== "input") return false;
  if (el.readOnly || el.disabled) return false;
  return TEXT_TYPES.has((el.getAttribute("type") || "").toLowerCase());
}

/** The button Enter in this field clicks, or null when there is none (or it isn't clear which). */
export function findEnterAction(el, event = {}) {
  if (!entersSubmit(el, event)) return null;
  if (el.form) return null; // a real <form>: the browser submits it on Enter (its submit button)
  const scope = el.closest(SCOPE);
  if (!scope) return null;
  // Only this scope's own buttons (not those of a form or dialog nested inside it).
  const own = [...scope.querySelectorAll(PRIMARY)].filter((b) => b.closest(SCOPE) === scope && isVisible(b));
  const preferred = own.filter((b) => b.hasAttribute("data-enter-default"));
  if (preferred.length === 1) return preferred[0];
  if (preferred.length > 1) return null;
  return own.length === 1 ? own[0] : null;
}

/** Handles one keydown; returns the button it clicked (or would have, when disabled), else null. */
export function handleEnter(event) {
  if (event.key !== "Enter" || event.defaultPrevented || event.isComposing || event.keyCode === 229) return null;
  if (event.shiftKey || event.altKey) return null;
  const button = findEnterAction(event.target, event);
  if (!button) return null;
  event.preventDefault(); // Enter belonged to the form: no new line, no other default action
  if (event.repeat) return null; // held down: submit once
  if (button.disabled || button.getAttribute("aria-disabled") === "true") return button; // not ready (e.g. saving)
  button.click();
  return button;
}

const lastClick = new WeakMap();

/** Ignores a second click on the same primary button within REPEAT_MS (double click, Enter + click). */
export function guardClick(event, now = Date.now()) {
  const button = event.target?.closest?.(PRIMARY);
  if (!button) return false;
  const last = lastClick.get(button);
  if (last != null && now - last < REPEAT_MS) {
    event.preventDefault();
    event.stopImmediatePropagation();
    return true;
  }
  lastClick.set(button, now);
  return false;
}

let installed = false;

/** Installs Enter-to-submit and the double-submit guard for the whole app (main.jsx, once). */
export function installEnterToSubmit(root = document) {
  if (installed) return;
  installed = true;
  // Capture phase for the guard: it runs before React's handlers and can stop a repeated click.
  root.addEventListener("click", (e) => guardClick(e), true);
  // Bubble phase for Enter: a field's own Enter handler (a list choosing an option, a chip input) runs
  // first and, by calling preventDefault, keeps Enter for itself.
  root.addEventListener("keydown", (e) => handleEnter(e));
}
