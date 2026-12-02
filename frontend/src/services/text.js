/* Person names: letters only (any language, with its vowel signs) and single spaces. Typing a
   number or a special character does nothing (the server checks the same: text_limits.py). */
export const lettersOnly = (value) => String(value || "").replace(/[^\p{L}\p{M} ]/gu, "").replace(/ {2,}/g, " ").replace(/^ +/, "");

/*
  Leading and trailing spaces: removed from every text field as soon as the person leaves it, in
  the whole web app, so what's on screen is what gets saved (the server trims too:
  backend services/trim_input.py). Left exactly as typed: passwords, passkeys, numbers, dates,
  search boxes, and any field marked data-keep-spaces.
*/
const TRIM_TYPES = new Set(["", "text", "email", "tel", "url"]);
const KEEP = /password|passkey|token|secret|otp/i;

function shouldTrim(el) {
  if (!el || el.readOnly || el.disabled || el.dataset?.keepSpaces !== undefined) return false;
  if (el.tagName === "TEXTAREA") return true;
  if (el.tagName !== "INPUT") return false;
  if (!TRIM_TYPES.has((el.getAttribute("type") || "").toLowerCase())) return false;
  const hint = `${el.name || ""} ${el.id || ""} ${el.className || ""} ${el.getAttribute("aria-label") || ""} ${el.autocomplete || ""}`;
  return !KEEP.test(hint);
}

export function installTrimOnBlur(root = document) {
  root.addEventListener("focusout", (e) => {
    const el = e.target;
    if (!shouldTrim(el)) return;
    const trimmed = el.value.trim();
    if (trimmed === el.value) return;
    // Set the value the way React notices it (its onChange runs with the trimmed text).
    const proto = el.tagName === "TEXTAREA" ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, trimmed);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }, true);
}
