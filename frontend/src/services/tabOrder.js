// Tab / Shift+Tab reach every field, button and link of the page, in screen order, in every browser.
// Safari's Tab skips buttons and links by default (unless "Press Tab to highlight each item" is on),
// so the move is made here by hand. Popups keep their own loop (useFocusTrap), which runs first.
const SELECTOR = [
  "a[href]", "button:not([disabled])", "input:not([disabled])", "select:not([disabled])",
  "textarea:not([disabled])", "summary", "[contenteditable='true']", "[tabindex]",
].join(", ");

function tabbable(root) {
  const seenRadio = new Set();
  return Array.from(root.querySelectorAll(SELECTOR)).filter((el) => {
    if (el.getAttribute("tabindex") === "-1" || el.type === "hidden") return false;
    if (el.closest("[inert], [aria-hidden='true']")) return false;
    if (el.getClientRects().length === 0) return false;
    // A radio group is one stop (its checked option, else the first), like the browser's own Tab
    if (el.type === "radio" && el.name) {
      const key = `${el.form ? "f" : "d"}:${el.name}`;
      if (seenRadio.has(key)) return false;
      const group = Array.from(root.querySelectorAll(`input[type="radio"][name="${CSS.escape(el.name)}"]`));
      const pick = group.find((r) => r.checked) || group[0];
      if (pick !== el) return false;
      seenRadio.add(key);
    }
    return true;
  });
}

export function installTabOrder() {
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Tab" || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    // An open popup keeps Tab inside itself
    const dialogs = document.querySelectorAll("[aria-modal='true']");
    const root = dialogs.length ? dialogs[dialogs.length - 1] : document.body;
    const items = tabbable(root);
    if (!items.length) return;
    e.preventDefault();
    const active = document.activeElement;
    const at = items.indexOf(active);
    let next;
    if (at !== -1) {
      next = (at + (e.shiftKey ? -1 : 1) + items.length) % items.length;
    } else if (active && active !== document.body && root.contains(active)) {
      // Focus is on something outside the list: go to the next / previous item after it on the page
      const after = items.findIndex((el) => active.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (e.shiftKey) next = (after === -1 ? items.length : after) - 1;
      else next = after;
      if (next < 0 || next >= items.length) next = e.shiftKey ? items.length - 1 : 0;
    } else {
      next = e.shiftKey ? items.length - 1 : 0;
    }
    items[next].focus();
  });
}

// Tab into a filled field puts the caret after its last letter (not before the first), in every
// text box, search box and description of the app. Clicking with the mouse still places it where clicked.
export function installCaretAtEnd() {
  let tabAt = 0;
  document.addEventListener("keydown", (e) => { if (e.key === "Tab") tabAt = Date.now(); }, true);
  document.addEventListener("focusin", (e) => {
    const el = e.target;
    if (Date.now() - tabAt > 300) return;
    const isText = el instanceof HTMLTextAreaElement
      || (el instanceof HTMLInputElement && /^(text|search|url|tel|password|email|number)$/i.test(el.type || "text"));
    if (!isText || el.readOnly) return;
    const end = String(el.value || "").length;
    // after the browser's own placement (some browsers select the whole text on Tab)
    requestAnimationFrame(() => {
      if (document.activeElement !== el) return;
      try {
        el.setSelectionRange(end, end);
      } catch {
        // email / number fields have no caret position to set; the browser keeps its own
      }
      if (el instanceof HTMLTextAreaElement) el.scrollTop = el.scrollHeight;
    });
  });
}
