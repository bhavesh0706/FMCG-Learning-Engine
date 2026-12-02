import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { REPEAT_MS, entersSubmit, findEnterAction, installEnterToSubmit } from "./enterSubmit";
import Modal from "../components/Modal";

beforeAll(() => installEnterToSubmit(document));
afterEach(() => { document.body.innerHTML = ""; });

// jsdom has no layout: treat every element as visible (as a real browser would for these fields).
Object.defineProperty(HTMLElement.prototype, "offsetParent", { configurable: true, get() { return this.parentNode; } });

const html = (markup) => {
  document.body.innerHTML = markup;
  return document.body;
};
const enter = (el, opts = {}) => fireEvent.keyDown(el, { key: "Enter", code: "Enter", ...opts });

describe("Enter / Return submits the form being filled in", () => {
  it("in a dialog: Enter in a field clicks the dialog's primary button, exactly once", () => {
    html(`<div role="dialog"><input id="name"><button class="btn btn-secondary">Cancel</button><button class="btn btn-primary" id="save">Save</button></div>`);
    const save = vi.fn();
    document.getElementById("save").addEventListener("click", save);
    enter(document.getElementById("name"));
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("in a page form marked data-enter-scope: Enter clicks its primary button", () => {
    html(`<div data-enter-scope><input id="q" type="number"><button class="btn btn-primary" id="add">Add</button></div>`);
    const add = vi.fn();
    document.getElementById("add").addEventListener("click", add);
    enter(document.getElementById("q"));
    expect(add).toHaveBeenCalledTimes(1);
  });

  it("multi-line text: Enter adds a line, Ctrl/Cmd + Enter submits", () => {
    html(`<div role="dialog"><textarea id="t"></textarea><button class="btn btn-primary" id="save">Save</button></div>`);
    const save = vi.fn();
    document.getElementById("save").addEventListener("click", save);
    const t = document.getElementById("t");
    expect(enter(t)).toBe(true); // not prevented: the browser inserts the new line
    expect(save).not.toHaveBeenCalled();
    enter(t, { metaKey: true });
    enter(t, { ctrlKey: true });
    expect(save).toHaveBeenCalledTimes(1); // the second press is within the repeat guard
  });

  it("never submits from search boxes, open lists, buttons, check boxes, Shift+Enter or while composing text", () => {
    html(`<div role="dialog">
      <input id="search" type="search"><input id="combo" role="combobox" aria-expanded="true">
      <input id="check" type="checkbox"><button id="other" class="btn">Other</button><input id="plain">
      <button class="btn btn-primary" id="save">Save</button></div>`);
    const save = vi.fn();
    document.getElementById("save").addEventListener("click", save);
    for (const id of ["search", "combo", "check", "other"]) enter(document.getElementById(id));
    enter(document.getElementById("plain"), { shiftKey: true });
    enter(document.getElementById("plain"), { isComposing: true });
    enter(document.getElementById("plain"), { keyCode: 229 });
    expect(save).not.toHaveBeenCalled();
  });

  it("does nothing when it isn't clear which button: several primary buttons and none marked default", () => {
    html(`<div role="dialog"><input id="f"><button class="btn btn-primary">Approve</button><button class="btn btn-primary">Return</button></div>`);
    expect(findEnterAction(document.getElementById("f"))).toBeNull();
  });

  it("data-enter-default picks the action when there are several", () => {
    html(`<div data-enter-scope><input id="f"><button class="btn btn-primary">Add plan</button>
      <button class="btn btn-primary" data-enter-default id="next">Next</button></div>`);
    expect(findEnterAction(document.getElementById("f")).id).toBe("next");
  });

  it("uses the field's own form: a dialog's button is not clicked from a page field, nested scopes stay separate", () => {
    html(`<div data-enter-scope id="outer"><input id="page"><button class="btn btn-primary" id="pageSave">Save recipe</button>
      <div data-enter-scope><input id="inner"><button class="btn btn-primary" id="innerSave">Save targets</button></div></div>
      <input id="loose"><button class="btn btn-primary">Unrelated</button>`);
    expect(findEnterAction(document.getElementById("page")).id).toBe("pageSave");
    expect(findEnterAction(document.getElementById("inner")).id).toBe("innerSave");
    expect(findEnterAction(document.getElementById("loose"))).toBeNull(); // not in any form: nothing happens
  });

  it("leaves real <form>s to the browser (they already submit on Enter)", () => {
    html(`<div role="dialog"><form><input id="f"><button type="submit">Sign in</button></form></div>`);
    expect(findEnterAction(document.getElementById("f"))).toBeNull();
  });

  it("a field that handles Enter itself (preventDefault) keeps it", () => {
    html(`<div role="dialog"><input id="chips"><button class="btn btn-primary" id="save">Save</button></div>`);
    const save = vi.fn();
    document.getElementById("save").addEventListener("click", save);
    const chips = document.getElementById("chips");
    chips.addEventListener("keydown", (e) => e.key === "Enter" && e.preventDefault());
    enter(chips);
    expect(save).not.toHaveBeenCalled();
  });

  it("a disabled button (busy saving, form invalid) is not clicked", () => {
    html(`<div role="dialog"><input id="f"><button class="btn btn-primary" id="save" disabled>Saving…</button></div>`);
    const save = vi.fn();
    document.getElementById("save").addEventListener("click", save);
    enter(document.getElementById("f"));
    expect(save).not.toHaveBeenCalled();
  });

  it("no duplicate submissions: a held-down key and a quick second click or Enter are ignored", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
      html(`<div role="dialog"><input id="f"><button class="btn btn-primary" id="save">Save</button></div>`);
      const save = vi.fn();
      const button = document.getElementById("save");
      button.addEventListener("click", save);
      const f = document.getElementById("f");
      enter(f);
      enter(f, { repeat: true }); // key held down
      fireEvent.click(button); // Enter then a click straight after
      expect(save).toHaveBeenCalledTimes(1);
      vi.setSystemTime(new Date(Date.now() + REPEAT_MS + 50));
      enter(f); // a deliberate second submission later works
      expect(save).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("text-like inputs count as fields; buttons and selects don't", () => {
    html(`<input id="a"><input id="b" type="email"><input id="c" type="file"><select id="d"></select><button id="e"></button>`);
    expect(entersSubmit(document.getElementById("a"))).toBe(true);
    expect(entersSubmit(document.getElementById("b"))).toBe(true);
    for (const id of ["c", "d", "e"]) expect(entersSubmit(document.getElementById(id))).toBe(false);
  });
});

describe("Enter in the app's dialogs (Modal)", () => {
  function AddCategory({ onSave }) {
    const [name, setName] = useState("");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const save = async () => {
      if (name.trim().length < 2) return setError("Enter a name.");
      setBusy(true);
      await onSave(name.trim());
      setBusy(false);
    };
    return (
      <Modal title="Add category" onClose={() => {}}
        footer={<button type="button" className="btn btn-primary" disabled={busy} onClick={save}>Add category</button>}>
        <input aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} />
        {error && <p role="alert">{error}</p>}
      </Modal>
    );
  }

  it("Enter gives the same validation message as clicking", () => {
    const onSave = vi.fn();
    render(<AddCategory onSave={onSave} />);
    enter(screen.getByLabelText("Name"));
    expect(screen.getByRole("alert").textContent).toBe("Enter a name.");
    expect(onSave).not.toHaveBeenCalled();
  });

  it("Enter saves what was typed, once, even when pressed again while saving", async () => {
    let finish;
    const onSave = vi.fn(() => new Promise((r) => { finish = r; }));
    render(<AddCategory onSave={onSave} />);
    const field = screen.getByLabelText("Name");
    fireEvent.change(field, { target: { value: "Breakfast Cereals" } });
    enter(field);
    await act(async () => {}); // re-render: the button is now disabled (saving)
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(Date.now() + REPEAT_MS + 50)); // past the repeat guard: only "busy" stops it
    enter(field);
    vi.useRealTimers();
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenCalledWith("Breakfast Cereals");
    await act(async () => finish());
  });
});
