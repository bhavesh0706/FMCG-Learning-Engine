import { getApprovedIngredients, setApprovedIngredients } from "../services/catalogAdminApi";
import Modal from "./Modal";
import { loadLov, lovValues, useLov } from "../services/lov";
import SectionIcon from "./SectionIcon";
import { confirmDialog } from "./ConfirmDialog";
import { useCallback, useEffect, useRef, useState } from "react";
import { downloadAttachment, viewAttachment, errorText, listStandards, removeAttachment, removeStandard, uploadAttachment } from "../services/nextApi";
import StandardRuleForm, { kindLabel, ruleCondition } from "./StandardRuleForm";
import { money as formatMoney } from "../services/currency";

/*
  Recipe tab extras (requirements points 1-3), from the server's recipe response:
  Costing (Usage %, Cost per KG, Cost in Use), Standards check, Attachments of the
  process, and steps of an earlier version (read-only: new recipes have no steps).
*/

const money = (v) => formatMoney(v); // in the currency chosen in Master > Currency
const sizeOf = (b) => (b > 1024 * 1024 ? `${(b / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round((b || 0) / 1024))} KB`);

export function CostingCard({ costing }) {
  const rows = costing?.ingredients || [];
  if (!rows.length) return null;
  return (
    <section className="recipe-card rc-tone rc-costing" aria-labelledby="costing-title">
      <header className="recipe-card-head">
        <div>
          <h3 id="costing-title">Costing</h3>
          <p className="muted">Cost in Use = Cost per KG × Usage % (the ingredient's cost in 1 kg of product).</p>
        </div>
        <span className={`status-chip ${costing.complete ? "is-ok" : "is-warn"}`}>
          {costing.complete ? "Costing complete" : `${costing.missing_costs.length} without a cost`}
        </span>
      </header>
      <div className="table-wrap">
        <table className="data-table ing-table">
          <thead>
            <tr>
              <th scope="col">Ingredient</th>
              <th scope="col" className="num-cell">Usage %</th>
              <th scope="col" className="num-cell">Cost per KG</th>
              <th scope="col" className="num-cell">Cost in Use</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.name}-${i}`}>
                <td><strong>{r.name}</strong></td>
                <td className="num-cell">{r.usage_pct == null ? "—" : `${r.usage_pct}%`}</td>
                <td className="num-cell">{money(r.cost_per_kg)}</td>
                <td className="num-cell">{money(r.cost_in_use)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td><strong>Recipe cost per {costing.batch_unit || "kg"}</strong></td>
              <td className="num-cell"><strong>100%</strong></td>
              <td className="num-cell muted">{costing.batch_cost != null ? `Total Batch Cost: ${money(costing.batch_cost)}` : ""}</td>
              <td className="num-cell"><strong>{money(costing.cost_per_kg)}</strong></td>
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  );
}

/* One titled box inside the Recipe standards card, so the check results, the approved
   ingredients and the rules read as three separate parts. */
function StdBlock({ tone, icon, title, count, aside, children }) {
  return (
    <section className={`std-block tone-${tone}`}>
      <header className="std-block-head">
        <span className="std-block-icon" aria-hidden="true"><SectionIcon name={icon} /></span>
        <div className="std-block-title">
          <h4>{title}{count != null && <span className="count-badge">{count}</span>}</h4>
        </div>
        {aside && <div className="std-block-aside">{aside}</div>}
      </header>
      <div className="std-block-body">{children}</div>
    </section>
  );
}

/* View only (a survey is collecting): the product's approved ingredients, marked "In recipe" when
   the survey's recipe uses them. Nothing can be ticked, added or removed. */
export function ApprovedIngredientsView({ productId, recipeIngredients = [] }) {
  const [list, setList] = useState(null);
  useEffect(() => {
    let alive = true;
    getApprovedIngredients(productId).then((d) => { if (alive) setList(d?.ingredients || []); }).catch(() => { if (alive) setList([]); });
    return () => { alive = false; };
  }, [productId]);
  if (list === null) return null;
  const used = new Set(recipeIngredients.map((n) => String(n || "").trim().toLowerCase()));
  return (
    <StdBlock tone="ingr" icon="ingredients" title="Approved Ingredients" count={list.length}>
      {list.length ? (
        <ul className="appr-chips appr-view" aria-label="Approved ingredients (view only)">
          {list.map((n) => (
            <li key={n} className={used.has(String(n).trim().toLowerCase()) ? "is-used" : ""}>
              <span>{n}</span>
              {used.has(String(n).trim().toLowerCase()) && <span className="appr-used" title="Used in this survey's recipe">In recipe</span>}
            </li>
          ))}
        </ul>
      ) : <p className="muted">No approved ingredients list for this product.</p>}
    </StdBlock>
  );
}

/* The ingredients this product's recipe may use. Once listed, the recipe editor offers only these
   (each once) and the server refuses others. Ingredients already in the recipe can't be removed. */
function ApprovedIngredients({ productId, approved, recipeIngredients, rules = [], onChanged }) {
  const [picking, setPicking] = useState(false); // the "Add approved ingredients" popup
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [chosen, setChosen] = useState([]); // ticked chips, to remove several at once
  const key = (n) => String(n || "").trim().toLowerCase();
  const inRecipe = new Set(recipeIngredients.map(key));
  const ticked = chosen.filter((n) => approved.includes(n)); // ignore names no longer in the list
  const toggle = (n) => setChosen((c) => (c.includes(n) ? c.filter((x) => x !== n) : [...c, n]));
  const allTicked = approved.length > 0 && ticked.length === approved.length;
  // An ingredient can't leave the list while rules set for it are still there: remove those rules first.
  const rulesFor = (names) => {
    const wanted = new Set(names.map(key));
    return rules.filter((r) => r.ingredient && wanted.has(key(r.ingredient)));
  };
  const blockedByRules = async (names) => {
    const found = rulesFor(names);
    if (!found.length) return false;
    const which = [...new Set(found.map((r) => r.ingredient))];
    await confirmDialog({
      title: `Remove the rules for ${which.join(", ")} first`,
      message: `${which.join(", ")} still ${which.length === 1 ? "has" : "have"} ${found.length === 1 ? "a rule" : `${found.length} rules`} in Configured Rules: `
        + `${found.map((r) => `“${r.name}”`).join(", ")}. Remove ${found.length === 1 ? "that rule" : "those rules"}, then remove the ingredient.`,
      confirmLabel: "OK", cancelLabel: null,
    });
    return true;
  };
  const removeOne = async (n) => {
    if (await blockedByRules([n])) return;
    const ok = await confirmDialog({
      title: `Remove “${n}”?`,
      message: inRecipe.has(key(n))
        ? "The current recipe uses it: the next recipe version must leave it out."
        : `${n} will no longer be approved for this product.`,
      confirmLabel: "Remove", danger: true,
    });
    if (!ok) return;
    save(approved.filter((a) => a !== n));
  };
  const removeTicked = async () => {
    if (await blockedByRules(ticked)) return;
    const used = ticked.filter((n) => inRecipe.has(key(n)));
    const ok = await confirmDialog({
      title: `Remove ${ticked.length} ingredient${ticked.length === 1 ? "" : "s"}?`,
      message: used.length
        ? `The current recipe uses ${used.join(", ")}: the next recipe version must leave ${used.length === 1 ? "it" : "them"} out.`
        : `${ticked.join(", ")} will no longer be approved for this product.`,
      confirmLabel: "Remove", danger: true,
    });
    if (!ok) return;
    await save(approved.filter((a) => !ticked.includes(a)));
    setChosen([]);
  };
  const save = async (list) => {
    setBusy(true);
    setError("");
    try {
      await setApprovedIngredients(productId, list);
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "The approved ingredients couldn't be saved."));
    } finally {
      setBusy(false);
    }
  };
  const add = async (names) => {
    const fresh = names.filter((n) => !approved.some((a) => key(a) === key(n)));
    if (!fresh.length) return;
    await save([...approved, ...fresh]);
    loadLov(true); // new ingredients are now in Master > Ingredient
    setPicking(false);
  };
  const missingFromList = recipeIngredients.filter((n) => !approved.some((a) => key(a) === key(n)));
  return (
    <StdBlock tone="ingr" icon="ingredients" title="Approved Ingredients" count={approved.length}
      hint={approved.length ? "The only ingredients the recipe may use, each once: they're offered in the recipe's ingredient dropdown."
        : "No list yet: any ingredient can be typed in the recipe. Add ingredients here to limit the recipe to them."}
      aside={missingFromList.length > 0 && (
        <button type="button" className="link-btn" disabled={busy} onClick={() => save([...approved, ...missingFromList])}>
          + Add the current recipe's {missingFromList.length} ingredient{missingFromList.length === 1 ? "" : "s"}
        </button>
      )}>
    <div className="appr">
      {approved.length > 0 && (
        <div className="appr-bulk">
          <label className="appr-check">
            <input type="checkbox" checked={allTicked} disabled={busy}
              onChange={() => setChosen(allTicked ? [] : [...approved])} />
            <span>{allTicked ? "Deselect all" : "Select all"}</span>
          </label>
          {ticked.length > 0 && (
            <button type="button" className="btn btn-danger-soft btn-sm" disabled={busy} onClick={removeTicked}>
              Remove selected ({ticked.length})
            </button>
          )}
        </div>
      )}
      {approved.length > 0 && (
        <ul className="appr-chips">
          {approved.map((n) => (
            <li key={n} className={`${inRecipe.has(key(n)) ? "is-used" : ""}${ticked.includes(n) ? " is-ticked" : ""}`}>
              <input type="checkbox" className="appr-tick" aria-label={`Select ${n}`} checked={ticked.includes(n)}
                disabled={busy} onChange={() => toggle(n)} />
              <span>{n}</span>
              {inRecipe.has(key(n)) && <span className="appr-used" title="Used in the current recipe">In recipe</span>}
              <button type="button" aria-label={`Remove ${n}`} title="Remove" disabled={busy} onClick={() => removeOne(n)}>×</button>
            </li>
          ))}
        </ul>
      )}
      <div className="appr-add">
        <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => setPicking(true)}>+ Add ingredients</button>
        <span className="muted small">Choose from Master › Ingredient, or add a new one (it is saved there too).</span>
      </div>
      {picking && <IngredientPicker approved={approved} busy={busy} onClose={() => setPicking(false)} onAdd={add} />}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
    </StdBlock>
  );
}

/* Popup: pick approved ingredients from Master › Ingredient, or add new ones (saved in the master). */
function IngredientPicker({ approved, busy, onClose, onAdd }) {
  useLov();
  const key = (n) => String(n || "").trim().toLowerCase().replace(/\s+/g, " ");
  const taken = new Set(approved.map(key));
  const allMaster = (lovValues("INGREDIENT") || []).map((v) => v.label);
  const master = allMaster.filter((n) => !taken.has(key(n)));
  const [q, setQ] = useState("");
  const [chosen, setChosen] = useState([]);
  const [fresh, setFresh] = useState("");
  const [note, setNote] = useState("");
  const [noteErr, setNoteErr] = useState(false);
  const needle = key(q);
  const shown = master.filter((n) => !needle || key(n).includes(needle));
  const toggle = (n) => setChosen((c) => (c.some((x) => key(x) === key(n)) ? c.filter((x) => key(x) !== key(n)) : [...c, n]));
  const addNew = () => {
    const name = fresh.replace(/,/g, " ").trim().replace(/\s+/g, " ");
    if (!name) return;
    // The same name (any capital / small letters or spacing) can't be added twice: pick it from the master.
    const approvedAs = approved.find((n) => key(n) === key(name));
    if (approvedAs) { setNoteErr(true); return setNote(`“${approvedAs}” is already an approved ingredient of this product.`); }
    const known = allMaster.find((n) => key(n) === key(name));
    if (known) {
      setNoteErr(true);
      setQ(known); // show it in the list above, ready to tick
      return setNote(`“${known}” already exists in the ingredient master, select it from the list above.`);
    }
    if (!chosen.some((x) => key(x) === key(name))) setChosen((c) => [...c, name]);
    setNoteErr(false);
    setNote(`${name} is new: it will be saved in Master › Ingredient.`);
    setFresh("");
  };
  const isNew = (n) => !master.some((m) => key(m) === key(n));
  // Return / Enter: adds the ticked ingredients. On an ingredient with nothing ticked yet it ticks that
  // one; in the search box with text typed it ticks the first match (Space still ticks a check box).
  const submit = () => { if (!busy && chosen.length) onAdd(chosen); };
  const onSearchKey = (e) => {
    if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
    e.preventDefault();
    if (needle && shown.length) { toggle(shown[0]); setQ(""); return; }
    submit();
  };
  const onTickKey = (n) => (e) => {
    if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
    e.preventDefault();
    if (chosen.length) submit(); else toggle(n);
  };
  return (
    <Modal title="Add ingredients" onClose={onClose}
      footer={<>
        <span className="muted small ap-count">{chosen.length} selected</span>
        <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn btn-primary" data-enter-default disabled={busy || !chosen.length} onClick={submit}>
          {busy ? "Saving…" : `Add ${chosen.length || ""} ingredient${chosen.length === 1 ? "" : "s"}`}
        </button>
      </>}>
      <input className="input" type="search" placeholder="Search the ingredient master" value={q} onChange={(e) => setQ(e.target.value)}
        aria-label="Search ingredients" autoFocus onKeyDown={onSearchKey} />
      <ul className="ing-pick">
        {shown.map((n) => {
          const on = chosen.some((x) => key(x) === key(n));
          return (
            <li key={n}>
              <label className={`ing-pick-item${on ? " is-on" : ""}`}>
                <input type="checkbox" checked={on} onChange={() => toggle(n)} onKeyDown={onTickKey(n)} />
                <span>{n}</span>
              </label>
            </li>
          );
        })}
        {!shown.length && <li className="muted small ing-pick-empty">{master.length ? `No ingredient matches “${q}”: add it below.` : "The master is empty: add the first ingredient below."}</li>}
      </ul>
      <div className="ing-new">
        <span className="field-label">New ingredient</span>
        <span className="ing-new-row">
          <input className="input" placeholder="e.g. Green Chile Powder" value={fresh} maxLength={80}
            aria-invalid={noteErr || undefined}
            onChange={(e) => { setFresh(e.target.value); setNote(""); setNoteErr(false); }} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addNew(); } }} />
          <button type="button" className="btn btn-secondary btn-sm" disabled={!fresh.trim()} onClick={addNew}>Add</button>
        </span>
        {note && <span className={noteErr ? "form-error ing-new-error" : "muted small"} role={noteErr ? "alert" : undefined}>{note}</span>}
      </div>
      {chosen.length > 0 && (
        <div className="ing-chosen">
          {chosen.map((n) => (
            <span key={n} className="ap-chip">{n}{isNew(n) && <em className="ing-new-tag">new</em>}
              <button type="button" aria-label={`Remove ${n}`} onClick={() => toggle(n)}>×</button>
            </span>
          ))}
        </div>
      )}
    </Modal>
  );
}

export function StandardsCard({ standards, productId, readOnly = true, onChanged, approved = null, recipeIngredients = [] }) {
  // Rules made for this product only (Super Admin adds, edits and removes them here)
  const [rules, setRules] = useState([]);
  // ONE rule editor at a time: { mode: "add", key } (a new rule; every Add gets a new key, so a new rule
  // always starts from a fresh form) or { mode: "edit", id } (that saved rule's own values).
  const [editor, setEditor] = useState(null);
  const editing = editor?.mode === "edit" ? editor.id : null;
  const adding = editor?.mode === "add";
  const dirtyRef = useRef(false); // the open editor has unsaved changes
  const onDirtyChange = useCallback((d) => { dirtyRef.current = d; }, []);
  const addKey = useRef(0);
  const loadRules = useCallback(() => {
    if (readOnly || !productId) return;
    listStandards(productId).then((r) => setRules(r.standards || [])).catch(() => {});
  }, [productId, readOnly]);
  useEffect(() => { loadRules(); }, [loadRules]);
  // Opening another editor closes the current one; its unsaved changes are dropped only when confirmed
  // (they are never carried into the next rule, and the saved rule itself is never changed).
  const openEditor = async (next) => {
    if (editor && dirtyRef.current) {
      const ok = await confirmDialog({ title: "Discard the unsaved rule?", message: "The changes you typed in the open rule aren't saved yet.",
        confirmLabel: "Discard changes", cancelLabel: "Keep editing", danger: true });
      if (!ok) return;
    }
    dirtyRef.current = false;
    setEditor(next);
  };
  const startAdding = () => { addKey.current += 1; openEditor({ mode: "add", key: addKey.current }); };
  const closeEditor = () => { dirtyRef.current = false; setEditor(null); };
  if (!standards) return null;
  const results = standards.results || [];
  const changed = () => { closeEditor(); loadRules(); onChanged?.(); };
  const remove = async (r) => {
    if (!(await confirmDialog({ title: `Remove the rule “${r.name}”?`, message: "The recipe is no longer checked against it.", confirmLabel: "Remove", danger: true }))) return;
    await removeStandard(r.id).catch(() => {});
    changed();
  };
  const SCOPE = { product: "This product", category: "Category", all: "All products" };
  return (
    <section className="recipe-card rc-tone rc-standards" aria-labelledby="standards-title">
      <header className="recipe-card-head">
        <div>
          <h3 id="standards-title"><SectionIcon name="standards" />{readOnly ? "Recipe standards" : "Recipe standards for this product"}</h3>
        </div>
      </header>
      {/* Check Results: only once a recipe is saved (before that there is nothing to check). */}
      {(readOnly || recipeIngredients.length > 0) && (
      <StdBlock tone="check" icon="standards" title="Check Results" count={results.length || null}
        hint="How the current recipe does against each rule: met or not met, and why."
        aside={results.length > 0 && (
          <span className={`status-chip ${standards.passed ? "is-ok" : "is-neg"}`}>
            {standards.passed ? `All ${results.length} met` : `${standards.failed_count} not met`}
          </span>
        )}>
      {results.length === 0 ? (
        <div className="std-empty"><strong>No standards configured yet</strong><span>Add a rule in Configured Rules: the recipe is then checked against it on every save.</span></div>
      ) : (
        <>
        <div className="table-wrap">
          <table className="data-table std-table">
            <thead>
              <tr><th scope="col">Standard</th><th scope="col">Expected</th><th scope="col">Actual</th><th scope="col">Status</th><th scope="col">Reason</th></tr>
            </thead>
            <tbody>
              {results.map((r) => (
                <tr key={r.rule_id} className={r.passed ? "std-row-ok" : "std-row-fail"}>
                  <td><strong>{r.name}</strong><span className="cell-sub">{SCOPE[r.scope] || ""}</span></td>
                  <td>{r.expected || "—"}</td>
                  <td>{r.actual || "—"}</td>
                  <td><span className={`status-chip ${r.passed ? "is-ok" : "is-neg"}`}>{r.status || (r.passed ? "MET" : "NOT MET")}</span></td>
                  <td className={r.passed ? "muted" : "std-reason"}>{r.reason || r.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        </>
      )}
      </StdBlock>
      )}
      {!readOnly && productId && approved && (
        <ApprovedIngredients productId={productId} approved={approved} recipeIngredients={recipeIngredients} rules={rules} onChanged={onChanged} />
      )}
      {!readOnly && productId && (
        <StdBlock tone="rules" icon="rules" title="Configured Rules" count={rules.length}
          hint="The rules this product's recipe is checked against. Add, edit or remove them here.">
        <div className="std-product-rules">
          {rules.length === 0 && !adding && <p className="muted small">No rules yet.</p>}
          <ul className="std-results">
            {rules.map((r) => editing === r.id ? (
              <li key={r.id} className="is-editing"><StandardRuleForm key={`edit-${r.id}`} productId={productId} rule={r} approved={approved || []} rules={rules}
                onSaved={changed} onCancel={closeEditor} onDirtyChange={onDirtyChange} /></li>
            ) : (
              <li key={r.id}>
                <span><strong>{r.name}</strong><span className="muted"> · {kindLabel(r)} · {ruleCondition(r)}</span></span>
                <span className="attach-actions">
                  <button type="button" className="link-btn" onClick={() => openEditor({ mode: "edit", id: r.id })}>Edit</button>
                  <button type="button" className="link-btn danger-link" onClick={() => remove(r)}>Remove</button>
                </span>
              </li>
            ))}
          </ul>
          {adding ? (
            <StandardRuleForm key={`add-${editor.key}`} productId={productId} approved={approved || []} rules={rules}
              onSaved={changed} onCancel={closeEditor} onDirtyChange={onDirtyChange} />
          ) : (approved || []).length === 0 ? (
            <>
              <button type="button" className="btn btn-primary btn-sm std-add" disabled>+ Add a rule for this product</button>
              <p className="form-hint-ok" role="status">Add ingredients in Approved Ingredients first.</p>
            </>
          ) : (
            <button type="button" className="btn btn-primary btn-sm std-add" onClick={startAdding}>+ Add a rule for this product</button>
          )}
        </div>
        </StdBlock>
      )}
    </section>
  );
}

/**
 * Process files (PDF, Word or JPG, up to 10 MB each). Optional. With children (the typed process),
 * it is the one "Production process" box: type the steps, attach files, or both.
 */
export function AttachmentsCard({ productId, attachments = [], readOnly, onChanged,
  title = "Process attachments", icon = "attach", tone = "rc-attach",
  hint = "Supporting files for the recipe process: specifications, photos, process sheets (PDF, Word or JPG, up to 10 MB each).",
  children }) {
  const merged = children != null;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pick = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    // Process attachments: PDF, Word or JPG, up to 10 MB (the server checks the same)
    if (!/\.(pdf|docx?|jpe?g)$/i.test(file.name)) return setError("Attach a PDF, Word (DOC / DOCX) or JPG file.");
    if (file.size > 10 * 1024 * 1024) return setError(`${file.name} is ${(file.size / 1048576).toFixed(1)} MB: the limit is 10 MB.`);
    if (!file.size) return setError("The file is empty.");
    setBusy(true);
    setError("");
    try {
      await uploadAttachment(productId, file);
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "The file couldn't be uploaded."));
    } finally {
      setBusy(false);
    }
  };
  const remove = async (a) => {
    if (!(await confirmDialog({ title: `Remove “${a.filename}”?`, message: "The file is deleted from this recipe.", confirmLabel: "Remove", danger: true }))) return;
    try {
      await removeAttachment(a.id);
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "The file couldn't be removed."));
    }
  };
  return (
    <section className={`recipe-card rc-tone ${tone}`} aria-labelledby="attach-title">
      <header className="recipe-card-head">
        <div>
          <h3 id="attach-title"><SectionIcon name={icon} />{title}{!merged && <> <span className="count-badge">{attachments.length}</span></>}</h3>
          <p className="muted">{hint}</p>
        </div>
        {!readOnly && (
          <label className={`btn btn-secondary btn-sm btn-attach${busy ? " is-busy" : ""}`}>
            {!busy && (
              <svg aria-hidden="true" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" />
              </svg>
            )}
            {busy ? "Uploading…" : "Attach a file"}
            <input type="file" hidden disabled={busy} onChange={pick}
              accept=".pdf,.doc,.docx,.jpg,.jpeg" />
          </label>
        )}
      </header>
      {children}
      {error && <p className="form-error" role="alert">{error}</p>}
      {merged && attachments.length > 0 && (
        <p className="process-files-label">Attached files <span className="count-badge">{attachments.length}</span></p>
      )}
      {attachments.length === 0 ? (
        !merged && <p className="muted">No files attached.</p>
      ) : (
        <ul className="attach-list">
          {attachments.map((a) => (
            <li key={a.id}>
              <span className="attach-name"><strong>{a.filename}</strong>
                <span className="muted"> · {sizeOf(a.size_bytes)}{a.recipe_version ? ` · v${a.recipe_version}` : ""}{a.uploaded_by ? ` · ${a.uploaded_by}` : ""}</span>
              </span>
              <span className="attach-actions">
                <button type="button" className="icon-btn attach-view" aria-label={`View ${a.filename}`} title="View"
                  onClick={() => viewAttachment(a).catch((err) => setError(errorText(err, "The file couldn't be opened.")))}>
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z" /><circle cx="12" cy="12" r="3" />
                  </svg>
                </button>
                <button type="button" className="link-btn" onClick={() => downloadAttachment(a).catch((err) => setError(errorText(err, "Download failed.")))}>Download</button>
                {!readOnly && <button type="button" className="link-btn danger-link" onClick={() => remove(a)}>Remove</button>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function LegacyStepsCard({ legacy }) {
  if (!legacy?.steps?.length) return null;
  return (
    <section className="recipe-card is-legacy" aria-labelledby="legacy-title">
      <header className="recipe-card-head">
        <div>
          <h3 id="legacy-title">Steps from version {legacy.version || "1"} <span className="status-chip is-neutral">Read-only</span></h3>
          <p className="muted">New recipe versions don't use steps; describe the process in the notes and attachments.</p>
        </div>
      </header>
      <ol className="process">
        {legacy.steps.map((s, i) => (
          <li key={i}>
            <span className="process-no">{i + 1}</span>
            <div className="process-body">
              <div className="process-title"><strong>{s.title}</strong>
                <span className="process-tags">{[s.temperature, s.duration].filter(Boolean).map((t) => <span key={t} className="ptag">{t}</span>)}</span>
              </div>
              {s.details && <p className="process-details">{s.details}</p>}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}