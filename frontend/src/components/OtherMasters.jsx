import { useCallback, useEffect, useMemo, useState } from "react";
import MoreText from "./MoreText";
import { WordCounter, overWords } from "./WordLimit";
import Modal from "./Modal";
import Select from "./Select";
import KpiIcon from "./KpiIcon";
import { confirmDialog } from "./ConfirmDialog";
import { useCan } from "../services/permissions";
import {
  addMasterValue, createMasterTable, deleteMasterTable, deleteMasterValue, listMasterTables, listMasterValues, masterError,
  updateMasterTable, updateMasterValue,
} from "../services/otherMastersApi";

/*
  Admin > Other Master: the master tables behind every list in the app
  (m_othermastername) and their values (m_othermasterdata).
    Active    the table can be used (inactive tables leave every list and take no new values)
    Can Edit  existing values may be changed
    Add Value new values may be added
  The server enforces the same rules (backend api/other_masters.py); here they only shape the screen.
*/

const fmt = (iso) => {
  const d = iso ? new Date(iso) : null;
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString(undefined, { day: "2-digit", month: "2-digit", year: "numeric" }) : "—";
};

/* One permission: a compact pill with its name and an Open / Closed switch (what it does: on hover). */
function Permission({ checked, onChange, title, text, disabled = false, hint }) {
  return (
    <label className={`om-perm${checked ? " is-on" : ""}${disabled ? " is-disabled" : ""}`} title={hint || text}>
      <strong>{title}</strong>
      <button type="button" role="switch" aria-checked={checked} aria-label={`${title}: ${text}`} disabled={disabled}
        className={`om-switch-track${checked ? " is-on" : ""}`} onClick={() => onChange(!checked)}>
        <span className="om-switch-knob" />
      </button>
    </label>
  );
}

/* Create or edit a master table. */
function TableDialog({ table, onClose, onSaved }) {
  const [form, setForm] = useState({
    name: table?.name || "", description: table?.description || "",
    is_active: table ? table.is_active : true, can_edit: table ? table.can_edit : true, allow_add: table ? table.allow_add : true,
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sys = Boolean(table?.is_system);
  // System lists whose new values the app can use (Question type: each works like a built-in type).
  const save = async () => {
    if (form.name.trim().length < 2) return setError("Enter the table name (at least 2 characters).");
    if (!form.description.trim()) return setError("Enter a description.");
    setBusy(true);
    setError("");
    try {
      const body = { ...form, name: form.name.trim(), description: form.description.trim() };
      onSaved(table ? await updateMasterTable(table.id, body) : await createMasterTable(body));
    } catch (e) {
      setError(masterError(e, "The table couldn't be saved."));
      setBusy(false);
    }
  };
  return (
    <Modal icon="master" title={table ? `Edit “${table.name}”` : "Create master table"}
      onClose={onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn btn-primary" disabled={busy || overWords(form.description)} onClick={save}>{busy ? "Saving…" : "Save"}</button>
      </>}>
      <div className="om-dialog">
        <div className="om-context">
          <span className="om-context-chip">{table ? `Table ID ${table.id}` : "Table ID: assigned on save"}</span>
          {table?.code && <span className="om-context-chip is-code">{table.code}</span>}
          {sys && <span className="om-context-chip is-warn">Built in</span>}
        </div>

        <section className="om-section" aria-label="Details">
          <h3 className="om-section-title">Details</h3>
          <label className="field">
            <span className="field-label">Table name <span className="req" aria-hidden="true">*</span></span>
            <input className="input" value={form.name} maxLength={150} autoFocus placeholder="e.g. Packaging type"
              onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <label className="field">
            <span className="field-label">Description <span className="req" aria-hidden="true">*</span></span>
            <textarea className="input" rows={2} maxLength={5000} value={form.description} placeholder="What this list holds and where it's used"
              onChange={(e) => setForm({ ...form, description: e.target.value })} />
            <WordCounter value={form.description} />
          </label>
        </section>

        <section className="om-section" aria-label="Permissions">
          <h3 className="om-section-title">Permissions</h3>
          <div className="om-perms">
            <Permission title="Active" text="The table can be used across the app." checked={form.is_active}
              onChange={(v) => setForm({ ...form, is_active: v })} />
            <Permission title="Can Edit" text="Existing values can be changed." checked={form.can_edit}
              onChange={(v) => setForm({ ...form, can_edit: v })} />
            <Permission title="Add Value" text="New values can be added." checked={form.allow_add}
              onChange={(v) => setForm({ ...form, allow_add: v })} />
          </div>
          {sys && (
            <p className="field-hint">
              Built into the app: you decide what people may do with it. Switching it off hides it from every list that uses it;
              it can't be deleted.
            </p>
          )}
        </section>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

/* Add a value, or edit one (its code stays: saved data uses it). */
function ValueDialog({ table, value, parentOptions, onClose, onSaved }) {
  const [form, setForm] = useState({
    code: value?.code || "", description: value?.description || "", is_active: value ? value.is_active : true,
    parent_id: value?.parent?.id ? String(value.parent.id) : (parentOptions[0] ? String(parentOptions[0].id) : ""),
    factor: value?.extra?.to_base != null ? String(value.extra.to_base) : "",
    density: value?.extra?.density != null ? String(value.extra.density) : "",
  });
  // Ingredients have a density (kg per litre): recipes use it to turn kg into litres and back.
  const isIngredient = table.code === "INGREDIENT";
  const densityNum = form.density.trim() === "" ? 0 : Number(form.density.replace(/,/g, "."));
  // A value inside a category with a base unit (Measurement unit: kg / L) is a unit of measure:
  // it has a conversion factor, which every recipe calculation uses.
  const parentOpt = parentOptions.find((p) => String(p.id) === form.parent_id);
  const base = value ? value.extra?.base : parentOpt?.extra?.base;
  const factorNum = Number(String(form.factor).replace(/,/g, ""));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (!value && !form.code.trim()) return setError("Enter the value code.");
    if (base && !(factorNum > 0)) return setError(`Enter the conversion factor: 1 ${form.code.trim() || "unit"} = how many ${base}?`);
    if (isIngredient && !(densityNum >= 0 && densityNum <= 25)) return setError("Enter the density as kg per litre, e.g. 1.03 (up to 25), or leave it empty.");
    setBusy(true);
    setError("");
    try {
      onSaved(value
        ? await updateMasterValue(value.id, {
          description: form.description.trim(), is_active: form.is_active, ...(base ? { factor: factorNum } : {}),
          ...(isIngredient ? { density: densityNum } : {}),
        })
        : await addMasterValue(table.id, {
          code: form.code.trim(), description: form.description.trim() || null, is_active: form.is_active,
          parent_id: table.parent ? Number(form.parent_id) || null : null,
          ...(base ? { factor: factorNum } : {}),
          ...(isIngredient && densityNum > 0 ? { density: densityNum } : {}),
        }));
    } catch (e) {
      setError(masterError(e, "The value couldn't be saved."));
      setBusy(false);
    }
  };
  return (
    <Modal icon="master" title={value ? `Edit “${value.code}”` : `Add a value to ${table.name}`} onClose={onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save"}</button>
      </>}>
      <div className="om-dialog">
        <div className="om-context">
          <span className="om-context-chip">Table: {table.name}</span>
          <span className="om-context-chip">{value ? `Data ID ${value.id}` : "Data ID: assigned on save"}</span>
        </div>

        <section className="om-section" aria-label="Value">
          <h3 className="om-section-title">Value</h3>
          {table.parent && (
            <label className="field">
              <span className="field-label">{table.parent.name} <span className="req" aria-hidden="true">*</span></span>
              <Select className="input" value={form.parent_id} disabled={Boolean(value)} onChange={(e) => setForm({ ...form, parent_id: e.target.value })}>
                {parentOptions.map((p) => <option key={p.id} value={String(p.id)}>{p.description}</option>)}
              </Select>
            </label>
          )}
          <div className="om-row-2">
            <label className="field">
              <span className="field-label">Value code <span className="req" aria-hidden="true">*</span></span>
              <input className="input" value={form.code} maxLength={80} autoFocus={!value} readOnly={Boolean(value)} disabled={Boolean(value)}
                placeholder="e.g. FIXED" onChange={(e) => setForm({ ...form, code: e.target.value })} />
              <span className="field-hint">{value ? "Kept as it is: saved data uses it." : "Stored by the app; can't change later."}</span>
            </label>
            <label className="field">
              <span className="field-label">Value description</span>
              <input className="input" value={form.description} maxLength={255} autoFocus={Boolean(value)} placeholder="e.g. Fixed"
                onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
          </div>
        </section>

        {base && (
          <section className="om-section" aria-label="Conversion">
            <h3 className="om-section-title">Conversion <span className="req" aria-hidden="true">*</span></h3>
            <div className="om-factor-box">
              <span className="om-factor-unit">1 {form.code.trim() || "unit"}</span>
              <span className="om-factor-eq">=</span>
              <input className="input" inputMode="decimal" value={form.factor} placeholder="e.g. 0.001"
                onChange={(e) => setForm({ ...form, factor: e.target.value.replace(/[^0-9.,eE-]/g, "") })} aria-label={`How many ${base} in one unit`} />
              <span className="om-factor-unit">{base}</span>
            </div>
            <p className="field-hint">Used by the batch size, costing and recipe standards. Between kg and litres, each ingredient's density (Master › Ingredient) is used.</p>
          </section>
        )}

        {isIngredient && (
          <section className="om-section" aria-label="Density">
            <h3 className="om-section-title">Density</h3>
            <div className="om-factor-box">
              <span className="om-factor-unit">1 L</span>
              <span className="om-factor-eq">=</span>
              <input className="input" inputMode="decimal" value={form.density} placeholder="1"
                onChange={(e) => setForm({ ...form, density: e.target.value.replace(/[^0-9.,]/g, "") })} aria-label="Kilograms in one litre" />
              <span className="om-factor-unit">kg</span>
            </div>
            <p className="field-hint">
              Turns kg into litres (and back) when a recipe batch is in another unit. Empty = 1, like water.
              Examples: milk 1.03, vegetable oil 0.92, honey 1.42.
            </p>
          </section>
        )}

        <section className="om-section" aria-label="Status">
          <h3 className="om-section-title">Status</h3>
          <div className="om-perms is-one">
            <Permission title="Active" text="Shown in the app's lists. Inactive values stay on saved data." checked={form.is_active}
              onChange={(v) => setForm({ ...form, is_active: v })} />
          </div>
        </section>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

/* Deleting a table created here removes its values too: type the name to confirm. */
function DeleteTableDialog({ table, onClose, onDeleted }) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ok = typed.trim() === table.name.trim();
  const go = async () => {
    setBusy(true);
    setError("");
    try {
      await deleteMasterTable(table.id);
      onDeleted();
    } catch (e) {
      setError(masterError(e, "The table couldn't be deleted."));
      setBusy(false);
    }
  };
  return (
    <Modal title={`Delete “${table.name}”?`} subtitle="This can't be undone." onClose={onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn btn-danger" disabled={!ok || busy} onClick={go}>{busy ? "Deleting…" : "Delete table"}</button>
      </>}>
      <p>The table and its {table.values} {table.values === 1 ? "value" : "values"} are deleted permanently.
        Lists that use it lose these choices. To keep them but stop using the table, make it inactive instead.</p>
      <label className="field">
        <span className="field-label">Type <strong>{table.name}</strong> to confirm</span>
        <input className="input" value={typed} autoFocus onChange={(e) => setTyped(e.target.value)} />
      </label>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

const PAGE_SIZES = [10, 20, 50, 0];
// The six question types the app itself knows how to ask and report (backend BUILT_IN_QUESTION_TYPES).
const BUILT_IN_TYPES = { rating: "Rating 1–5", yes_no: "Yes / No", single_choice: "Single choice (one answer)",
  multiple_choice: "Multiple choice (many answers)", preference: "Preference (Sample A vs B)", text: "Text answer" }; // 0 = all on one page
// The six recipe standard rules the app knows how to check (backend BUILT_IN_STANDARD_TYPES).
const BUILT_IN_STANDARDS = { required_ingredient: "Must contain an ingredient", ingredient_share: "Ingredient usage % of the batch",
  ingredient_cost_per_kg: "Ingredient cost at most (per UOM)", max_cost_per_kg: "Recipe cost at most (per UOM, whole recipe)",
  costs_complete: "Every ingredient has a cost per KG", custom: "Custom rule (by quantity)" };
// Lists whose new values work like a built-in value, with those built-in values.
const WORKS_LIKE = { QUESTION_TYPE: BUILT_IN_TYPES, RECIPE_STANDARD_TYPE: BUILT_IN_STANDARDS };

/* The same pager as the Home page's tables (App.jsx Pager, styles .pager). */
function Pager({ total, page, pages, size, onSize, onPage }) {
  const from = total ? (page - 1) * (size || total) + 1 : 0;
  const to = size ? Math.min(page * size, total) : total;
  return (
    <nav className="pager" aria-label="Values pages">
      <span className="muted">Showing {from}–{to} of {total}</span>
      <div className="pager-controls">
        <div className="pager-size">
          <label htmlFor="om-page-size">Rows per page</label>
          <Select id="om-page-size" className="select select-sm" value={size} onChange={(e) => onSize(Number(e.target.value))}>
            {PAGE_SIZES.map((n) => <option key={n} value={n}>{n > 0 ? n : "All"}</option>)}
          </Select>
        </div>
        <div className="pager-buttons">
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onPage(page - 1)} disabled={page <= 1}>Previous</button>
          <span className="pager-page" aria-current="page">Page {page} of {pages}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onPage(page + 1)} disabled={page >= pages}>Next</button>
        </div>
      </div>
    </nav>
  );
}

export default function OtherMasters() {
  const { can } = useCan(); // actions iAppsControl allows (all of them unless it enforces permissions)
  // Values of the built-in lists (LOV) and of other tables are separate actions there
  const canAddValue = can("fmcg.masters.value_add") || can("fmcg.masters.lov_add");
  const canEditValue = can("fmcg.masters.value_edit") || can("fmcg.masters.lov_edit");
  const [tables, setTables] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null); // { table, values, parent_options }
  const [dialog, setDialog] = useState(null);
  const [, setNotice] = useState(""); // success messages are no longer shown
  const [vq, setVq] = useState(""); // search in the selected table's values
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(() => {
    try { const saved = localStorage.getItem("fmcg.om.pageSize"); return saved !== null && PAGE_SIZES.includes(Number(saved)) ? Number(saved) : 10; } catch { return 10; }
  });
  const changeSize = (n) => {
    setSize(n);
    setPage(1);
    try { localStorage.setItem("fmcg.om.pageSize", String(n)); } catch { /* storage blocked */ }
  };
  const openTable = (id) => { setSelectedId(id); setNotice(""); setVq(""); setPage(1); };

  const loadTables = useCallback(async () => {
    try {
      const d = await listMasterTables();
      setTables(d.tables);
      setError("");
      setSelectedId((cur) => cur ?? d.tables[0]?.id ?? null);
    } catch (e) {
      setError(masterError(e, "The master tables couldn't be loaded."));
    }
  }, []);
  const loadDetail = useCallback(async (id) => {
    if (!id) return setDetail(null);
    try {
      setDetail(await listMasterValues(id));
    } catch (e) {
      setError(masterError(e, "The table couldn't be loaded."));
    }
  }, []);
  useEffect(() => { loadTables(); }, [loadTables]);
  useEffect(() => { loadDetail(selectedId); }, [selectedId, loadDetail]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (tables || []).filter((t) => !needle || `${t.name} ${t.code} ${t.description || ""}`.toLowerCase().includes(needle));
  }, [tables, q]);
  const t = detail?.table;
  const allValues = detail?.values || [];
  const needleV = vq.trim().toLowerCase();
  const filtered = needleV
    ? allValues.filter((v) => `${v.code} ${v.description || ""} ${v.parent?.description || ""}`.toLowerCase().includes(needleV))
    : allValues;
  const pages = size ? Math.max(1, Math.ceil(filtered.length / size)) : 1;
  const current = Math.min(page, pages);
  const pageValues = size ? filtered.slice((current - 1) * size, current * size) : filtered;
  const isUnits = Boolean(detail?.parent_options?.some((p) => p.extra?.base)); // a table of units of measure
  const isIngredients = t?.code === "INGREDIENT"; // each ingredient has a density (kg per litre)
  // What the server allows (api/other_masters.py may_add / may_edit), with its reason.
  const addProblem = t?.add_problem || "";
  const editProblem = t?.edit_problem || "";
  const isQuestionTypes = Boolean(t && WORKS_LIKE[t.code]); // lists whose new values work like a built-in one
  const refresh = async (msg) => {
    setNotice(msg || "");
    await Promise.all([loadTables(), loadDetail(selectedId)]);
  };
  const deleteValue = async (v) => {
    const name = v.description && v.description !== v.code ? `${v.description} (${v.code})` : v.code;
    if (v.delete_problem) {
      // Can't be deleted: say why, and offer deactivating instead (same result for every list).
      const off = await confirmDialog({
        title: `“${name}” can't be deleted`,
        message: v.delete_problem,
        confirmLabel: v.is_active && !editProblem ? "Deactivate Instead" : "OK",
        cancelLabel: v.is_active && !editProblem ? "Close" : null,
      });
      if (off && v.is_active && !editProblem) toggleValue(v);
      return;
    }
    const ok = await confirmDialog({
      title: `Delete “${name}”?`,
      message: `${v.delete_warning ? `${v.delete_warning} ` : ""}It is removed from this table and from every list in the app. This can't be undone: to only hide it, deactivate it instead.`,
      confirmLabel: "Delete", danger: true,
    });
    if (!ok) return;
    try {
      await deleteMasterValue(v.id);
      refresh(`“${v.code}” was deleted.`);
    } catch (e) {
      setError(masterError(e, "The value couldn't be deleted."));
    }
  };
  const askDeleteTable = async () => {
    if (!t.built_in) return setDialog({ type: "delete" });
    await confirmDialog({
      title: `“${t.name}” can't be deleted`,
      message: "It's built into the app: screens and reports read it, so it must stay. You can delete the values nobody uses, deactivate values, or switch the whole table off with Edit Table > Active.",
      confirmLabel: "OK", cancelLabel: null,
    });
  };
  const toggleValue = async (v) => {
    try {
      await updateMasterValue(v.id, { is_active: !v.is_active });
      refresh(`“${v.code}” is now ${v.is_active ? "inactive" : "active"}.`);
    } catch (e) {
      setError(masterError(e, "The value couldn't be changed."));
    }
  };

  return (
    <section className="catalog om-page" aria-labelledby="om-title">
      <header className="home-head">
        <div className="page-heading">
          <h1 id="om-title">Master</h1>
        </div>
        <div className="catalog-head-actions">
          {can("fmcg.masters.table_create") && (
            <button type="button" className="btn btn-primary" onClick={() => setDialog({ type: "table" })}>Create table</button>
          )}
        </div>
      </header>

      {error && (
        <div className="catalog-notice is-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setError(""); refresh(""); }}>Try again</button>
        </div>
      )}

      <div className="home-stats page-kpis">
        <div className="h-stat kpi-card tone-brand">
          <KpiIcon name="categories" />
          <span className="h-stat-label">Master tables</span>
          <span className="h-stat-value">{tables ? tables.length : "—"}</span>
          <span className="h-stat-note">{tables ? `${tables.filter((x) => x.is_active).length} active` : "loading…"}</span>
        </div>
        <div className="h-stat kpi-card tone-teal">
          <KpiIcon name="questions" />
          <span className="h-stat-label">Values in this table</span>
          <span className="h-stat-value">{t ? t.values : "—"}</span>
          <span className="h-stat-note">{t ? `in ${t.name}` : "choose a table"}</span>
        </div>
        {/* Active values: the ones offered in the app's dropdowns; inactive ones stay on saved data but can't be chosen. */}
        <div className="h-stat kpi-card tone-pos">
          <KpiIcon name="analyzed" />
          <span className="h-stat-label">Active values</span>
          <span className="h-stat-value">{t ? t.active_values : "—"}</span>
          <span className="h-stat-note">{t ? (t.values - t.active_values ? `shown in dropdowns · ${t.values - t.active_values} inactive (hidden)` : "all shown in the app's dropdowns") : "choose a table"}</span>
        </div>
      </div>

      <div className="catalog-layout">
        <aside className="panel catalog-sidebar" aria-label="Master tables">
          <p className="sidebar-label">Master tables</p>
          <input type="search" className="search om-side-search" placeholder="Search tables" value={q}
            onChange={(e) => setQ(e.target.value)} aria-label="Search tables" />
          {!tables ? <p className="muted">Loading…</p> : (
            <ul className="sidebar-list">
              {shown.map((x) => (
                <li key={x.id}>
                  <button type="button" className={`${x.id === selectedId ? "is-on" : ""}${x.is_active ? "" : " is-inactive"}`}
                    onClick={() => openTable(x.id)}>
                    <span>{x.name}</span>
                    <span className="sidebar-count">{x.is_active ? x.values : <span className="status-chip is-neutral">Inactive</span>}</span>
                  </button>
                </li>
              ))}
              {!shown.length && <li className="muted small">No tables match “{q}”.</li>}
            </ul>
          )}
          {can("fmcg.masters.table_create") && (
            <button type="button" className="sidebar-add" onClick={() => setDialog({ type: "table" })}>+ Create table</button>
          )}
        </aside>

        <section className="panel catalog-main" aria-labelledby="om-table-title">
          {!t ? <p className="muted table-empty">Choose a master table.</p> : (
            <>
              <div className="catalog-main-head">
                <div>
                  <h2 className="panel-title" id="om-table-title">
                    {t.name}
                    {t.built_in && <span className="status-chip is-neutral om-chip">Built in</span>}
                    {!t.is_active && <span className="status-chip is-neutral om-chip">Inactive</span>}
                  </h2>
                  <p className="muted">Table ID {t.id} · {t.code}{t.parent ? ` · values belong to ${t.parent.name}` : ""}</p>
                  <MoreText className="muted" text={t.description} />
                  <p className="om-flags">
                    <span className={`status-chip ${t.is_active ? "is-ok" : "is-neutral"}`}>Active: {t.is_active ? "Yes" : "No"}</span>
                    <span className={`status-chip ${t.can_edit ? "is-ok" : "is-neutral"}`}>Can edit: {t.can_edit ? "Yes" : "No"}</span>
                    <span className={`status-chip ${!addProblem ? "is-ok" : "is-neutral"}`}>Add value: {!addProblem ? "Yes" : "No"}</span>
                  </p>
                </div>
                <div className="catalog-main-actions">
                  {canAddValue && (
                    <button type="button" className="btn btn-primary btn-sm" disabled={Boolean(addProblem)} title={addProblem}
                      onClick={() => setDialog({ type: "value" })}>Add value</button>
                  )}
                  {can("fmcg.masters.table_edit") && (
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setDialog({ type: "table", table: t })}>Edit table</button>
                  )}
                  {can("fmcg.masters.table_delete") && (
                    <button type="button" className="btn btn-danger btn-sm" onClick={askDeleteTable}>Delete table</button>
                  )}
                </div>
              </div>
              {addProblem && <p className="field-hint om-why">New values can't be added: {addProblem}</p>}
              {isQuestionTypes && !addProblem && (
                <p className="field-hint om-why">{t.code === "RECIPE_STANDARD_TYPE"
                  ? "A new rule type appears straight away in the rule type list of every product's Recipe standards, as a written rule that people check."
                  : "A new question type appears straight away in the Question type list of every product's survey questions, answered as free text."}</p>
              )}

              {allValues.length > 0 && (
                <div className="table-toolbar">
                  <input type="search" className="search" placeholder={`Search ${t.name.toLowerCase()} values`} value={vq}
                    onChange={(e) => { setVq(e.target.value); setPage(1); }} aria-label="Search values" />
                </div>
              )}
              {allValues.length > 0 && filtered.length === 0 ? (
                <p className="muted table-empty">No values match “{vq}”.</p>
              ) : detail.values.length === 0 ? (
                <div className="catalog-empty">
                  <strong>No values yet</strong>
                  <p>{addProblem || "Add the first value of this table."}</p>
                </div>
              ) : (
                <div className="table-wrap">
                  <table className="data-table om-table">
                    <thead>
                      <tr>
                        <th scope="col">ID</th>
                        {t.parent && <th scope="col">{t.parent.name}</th>}
                        <th scope="col">Value code</th>
                        <th scope="col">Description</th>
                        {isUnits && <th scope="col">Conversion</th>}
                        {isIngredients && <th scope="col">Density</th>}
                        <th scope="col">Status</th>
                        <th scope="col">Last changed</th>
                        <th scope="col"><span className="visually-hidden">Actions</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      {pageValues.map((v) => (
                        <tr key={v.id} className={v.is_active ? "" : "is-muted"}>
                          <td className="muted">{v.id}</td>
                          {t.parent && <td>{v.parent?.description || "—"}</td>}
                          <td><strong>{v.code}</strong></td>
                          <td>{v.description && v.description !== v.code ? v.description : <span className="muted">—</span>}</td>
                          {isUnits && <td>{v.extra?.to_base != null ? `1 ${v.code} = ${Number(v.extra.to_base).toLocaleString(undefined, { maximumSignificantDigits: 12 })} ${v.extra.base || ""}` : "—"}</td>}
                          {isIngredients && <td>{v.extra?.density != null ? `${Number(v.extra.density)} kg per L` : <span className="muted">1 kg per L (default)</span>}</td>}
                          <td><span className={`status-chip ${v.is_active ? "is-ok" : "is-neutral"}`}>{v.is_active ? "Active" : "Inactive"}</span></td>
                          <td className="muted small">{fmt(v.mod_at || v.created_at)}{(v.mod_by || v.created_by) ? ` · ${v.mod_by || v.created_by}` : ""}</td>
                          <td className="om-row-actions">
                            {canEditValue && (
                              <button type="button" className="link-btn" disabled={Boolean(editProblem)} title={editProblem}
                                onClick={() => setDialog({ type: "value", value: v })}>Edit</button>
                            )}
                            {canEditValue && (
                              <button type="button" className="link-btn" disabled={Boolean(editProblem)} title={editProblem}
                                onClick={() => toggleValue(v)}>{v.is_active ? "Deactivate" : "Activate"}</button>
                            )}
                            {can("fmcg.masters.value_delete") && (
                              <button type="button" className="link-btn danger-link" disabled={Boolean(editProblem)} title={editProblem || v.delete_problem || "Delete"}
                                onClick={() => deleteValue(v)}>Delete</button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <Pager total={filtered.length} page={current} pages={pages} size={size} onSize={changeSize} onPage={setPage} />
                </div>
              )}
            </>
          )}
        </section>
      </div>

      {dialog?.type === "delete" && t && (
        <DeleteTableDialog table={t} onClose={() => setDialog(null)}
          onDeleted={() => { setDialog(null); setSelectedId(null); setDetail(null); setNotice(`“${t.name}” and its values were deleted.`); loadTables(); }} />
      )}
      {dialog?.type === "table" && (
        <TableDialog table={dialog.table} onClose={() => setDialog(null)}
          onSaved={(saved) => {
            setDialog(null);
            setSelectedId(saved.id);
            refresh(dialog.table ? `“${saved.name}” was saved.` : `“${saved.name}” was created (ID ${saved.id}). Add its values below.`);
          }} />
      )}
      {dialog?.type === "value" && t && (
        <ValueDialog table={t} value={dialog.value} parentOptions={detail.parent_options || []} onClose={() => setDialog(null)}
          onSaved={(v) => { setDialog(null); refresh(dialog.value ? `“${v.code}” was saved.` : `“${v.code}” was added to ${t.name}.`); }} />
      )}
    </section>
  );
}
