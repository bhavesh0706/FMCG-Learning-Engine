import { lovLabel, masterOptions } from "../services/lov";
import { WordCounter, overWords } from "./WordLimit";
import { Fragment, useEffect, useState } from "react";
import Modal from "./Modal";
import Select from "./Select";
import { confirmDialog } from "./ConfirmDialog";
import {
  applyQuestionTemplate, categoryQuestionSets, createQuestionTemplate, listCategories, listQuestionTemplates, questionSourceProducts,
  removeQuestionTemplate, updateQuestionTemplate,
} from "../services/catalogAdminApi";

/* Reusable survey questions, by product category.
   - UseTemplateDialog (Add project > Survey questions): this category's templates first, then the
     general ones (any category), then other categories'; or an earlier product's questions (same
     category first). Copied into this product as its own questions; {product} reads its name.
   - SaveTemplateDialog: this product's current questions saved as a template for its category
     (or for every category).
   - QuestionTemplatesPage (Super Admin > Settings > Question Templates): create, edit and remove
     templates per category. */

const TYPE = { rating: "Rating 1–5", single_choice: "Single choice (one answer)", multiple_choice: "Multiple choice (many answers)", yes_no: "Yes / No",
  text: "Text answer", preference: "Preference (A vs B)", number: "Number" };
const errorText = (e, fallback) => {
  const d = e?.response?.data?.detail;
  if (Array.isArray(d)) return d.map((x) => String(x?.msg || "").replace(/^Value error, /, "")).filter(Boolean).join(" ") || fallback;
  return typeof d === "string" ? d : d?.message || fallback;
};
const GENERAL = "General (All Categories)";

/** Active categories, for the Category boxes. */
function useCategories() {
  const [categories, setCategories] = useState(null);
  useEffect(() => {
    let alive = true;
    listCategories(false)
      .then((d) => alive && setCategories((d?.categories || d || []).filter((c) => c.is_active !== false)
        .sort((a, b) => a.name.localeCompare(b.name))))
      .catch(() => alive && setCategories([]));
    return () => { alive = false; };
  }, []);
  return categories;
}

/* ---------------------------------------------------------------- Use a template */

const TABS = [["categories", "By Category"], ["templates", "Saved Templates"], ["products", "Earlier Products"]];
const TAB_ITEM = { categories: "category", templates: "template", products: "product" };

export function UseTemplateDialog({ product, currentCount, onClose, onApplied }) {
  // By Category first: products of one category are usually asked the same questions
  const [tab, setTab] = useState("categories");
  const [templates, setTemplates] = useState(null);
  const [products, setProducts] = useState(null);
  const [categories, setCategories] = useState(null);
  const [chosen, setChosen] = useState(null); // {kind, item}
  const [version, setVersion] = useState(null); // Earlier products: a recipe version's own questions (null = current)
  const [replace, setReplace] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    listQuestionTemplates(product.category_id).then((d) => {
      const list = d?.templates || [];
      setTemplates(list);
      // The product's own category has a template: suggest it
      const mine = list.find((t) => t.relevance === "category");
      if (mine) setChosen((c) => c || { kind: "templates", item: mine });
    }).catch(() => setTemplates([]));
    questionSourceProducts(product.id, product.category_id).then((d) => setProducts(d?.products || [])).catch(() => setProducts([]));
    categoryQuestionSets(product.id).then((d) => {
      const list = d?.categories || [];
      setCategories(list);
      // This product's own category: suggested at once
      const mine = list.find((c) => c.id === product.category_id);
      if (mine) setChosen((c) => c || { kind: "categories", item: mine });
    }).catch(() => setCategories([]));
  }, [product.id, product.category_id]);
  const list = tab === "templates" ? templates : tab === "products" ? products : categories;
  // Headings: this category, general (templates only), other categories
  const groupOf = (item) => {
    if (tab === "categories") return item.id === product.category_id ? "category" : "other";
    if (tab === "templates") return item.relevance || (item.category_id == null ? "general" : item.category_id === product.category_id ? "category" : "other");
    return item.category_id === product.category_id ? "category" : "other";
  };
  const categoryName = product.category_name || (list || []).find((i) => groupOf(i) === "category")?.[tab === "categories" ? "name" : "category_name"] || "This category";
  const HEADINGS = {
    category: tab === "categories" ? "This Product's Category" : `For ${categoryName}`,
    general: "General · Any Category",
    other: "Other Categories",
  };
  const choose = (item) => {
    setChosen({ kind: tab, item });
    setVersion(null);
    setError("");
  };
  // Earlier product with recipe versions that asked different questions: the chosen version's set
  const versions = chosen?.kind === "products" ? chosen.item.versions || [] : [];
  const versionSet = versions.find((v) => v.version === version && !v.current);
  const sourceQuestions = versionSet ? versionSet.questions : chosen?.item?.questions || [];
  const preview = sourceQuestions.map((q) => ({ ...q, text: String(q.text || "").replaceAll("{product}", product.name) }));
  const total = (replace ? 0 : currentCount) + preview.length;
  const removeTemplate = async (t) => {
    const ok = await confirmDialog({
      title: `Delete “${t.name}”?`, danger: true, confirmLabel: "Delete Template",
      message: "It is no longer offered when setting survey questions. Products that already use its questions keep them.",
    });
    if (!ok) return;
    setError("");
    try {
      await removeQuestionTemplate(t.id);
      setTemplates((list) => (list || []).filter((x) => x.id !== t.id));
      setChosen((c) => (c?.kind === "templates" && c.item.id === t.id ? null : c));
    } catch (e) {
      setError(errorText(e, "The template couldn't be deleted. Try again."));
    }
  };
  const use = async () => {
    setBusy(true);
    setError("");
    try {
      const it = chosen.item;
      const source = chosen.kind === "templates" ? { template_id: it.id }
        : chosen.kind === "categories" ? (it.source_kind === "template" ? { template_id: it.source_id } : { from_product_id: it.source_id })
          : { from_product_id: it.id, ...(versionSet ? { from_version: versionSet.version } : {}) };
      await applyQuestionTemplate({ product_id: product.id, replace, ...source });
      onApplied(`${preview.length} questions ${replace ? "now replace the earlier ones" : "added"}: edit, remove or add questions below.`);
    } catch (e) {
      setError(errorText(e, "The questions couldn't be copied. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Use existing question template" size="wide" onClose={onClose}
      footer={(
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" onClick={use} disabled={!chosen || busy || total > 10}>
            {busy ? "Copying…" : "Use these questions"}
          </button>
        </>
      )}>
      <div className="segmented" role="tablist" aria-label="Take the questions from">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "is-active" : ""}
            onClick={() => { setTab(k); setChosen(null); setVersion(null); setError(""); }}>{label}</button>
        ))}
      </div>
      <div className="qt-grid">
        <ul className="qt-list" aria-label={TABS.find(([k]) => k === tab)[1]}>
          {list == null && <li className="muted">Loading…</li>}
          {list?.length === 0 && (
            <li className="muted">{tab === "templates" ? "No saved templates yet: save a question set with Save as template."
              : tab === "categories" ? "No category has survey questions yet." : "No other product has survey questions yet."}</li>
          )}
          {(list || []).map((item, i) => {
            const group = groupOf(item);
            const first = i === 0 || groupOf(list[i - 1]) !== group;
            return (
              <Fragment key={item.id}>
                {first && <li className={`qt-group qt-group-${group}`} aria-hidden="true">{HEADINGS[group]}</li>}
                <li className={tab === "templates" ? "qt-row" : undefined}>
                  <button type="button" className={`qt-item${group === "category" ? " is-relevant" : ""}${chosen?.item?.id === item.id && chosen?.kind === tab ? " is-chosen" : ""}`}
                    onClick={() => choose(item)}>
                    <strong>{item.name}</strong>
                    <span className="muted small">
                      {tab === "categories"
                        ? `${item.question_count} questions · from ${item.source_kind === "template" ? "template" : ""} ${item.source_name}`.replace("from  ", "from ")
                        : `${item.question_count} questions · ${item.category_name || (tab === "templates" ? "Any category" : "No category")}`}
                      {tab === "products" && item.versions?.length > 1 && <span className="qt-versions"> · {item.versions.length} recipe versions</span>}
                    </span>
                  </button>
                  {/* A saved template can be deleted here (products already using its questions keep them) */}
                  {tab === "templates" && (
                    <button type="button" className="qt-delete" aria-label={`Delete template ${item.name}`} title="Delete template"
                      disabled={busy} onClick={() => removeTemplate(item)}>
                      <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
                        <path d="M4 7h16M9 7V5h6v2M7 7l1 12h8l1-12M10 11v5M14 11v5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                    </button>
                  )}
                </li>
              </Fragment>
            );
          })}
        </ul>
        <div className="qt-preview">
          {!chosen ? <p className="muted">Choose a {TAB_ITEM[tab]} to see its questions.</p> : (
            <>
              {chosen.kind === "categories" && (
                <p className="qt-source muted small">
                  The questions {chosen.item.name} products are asked, from {chosen.item.source_kind === "template" ? "its template" : ""} “{chosen.item.source_name}”,
                  with {product.name}'s name in them.
                </p>
              )}
              {versions.length > 1 && (
                <label className="field qt-version">
                  <span className="field-label">Recipe Version</span>
                  <Select className="input" value={version == null ? "" : String(version)} aria-label="Recipe version"
                    onChange={(e) => { setVersion(e.target.value ? Number(e.target.value) : null); setError(""); }}>
                    {versions.map((v) => (
                      <option key={v.version ?? "current"} value={v.current ? "" : String(v.version)}>
                        {v.current ? `Recipe v${v.version ?? "—"} · Current Questions` : `Recipe v${v.version} · Asked In Survey ${v.survey}`}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
              <ol>
                {preview.map((q, i) => (
                  <li key={i}><span>{q.text}{q.required !== false && q.required !== 0 && <span className="req" title="Mandatory"> *</span>}</span> <span className="status-chip is-neutral">{q.type_code === "other" && q.type_label ? `Other: ${q.type_label}` : lovLabel("QUESTION_TYPE", q.type_code || q.question_type, TYPE[q.question_type] || q.question_type)}{q.allow_other ? " + Other" : ""}</span>
                    {Array.isArray(q.options) && q.options.length > 0 && <span className="muted small"> · {q.options.join(" / ")}</span>}
                  </li>
                ))}
              </ol>
              {/* Kept apart from the questions above: how the chosen questions are used */}
              <fieldset className="qt-mode">
                <legend>How to use these questions</legend>
                <label className={`qt-mode-opt${replace ? " is-on" : ""}`}>
                  <input type="radio" name="qt-mode" checked={replace} onChange={() => setReplace(true)} />
                  <span>{currentCount ? `Replace the current ${currentCount} questions with these` : "Use these questions"}</span>
                </label>
                <label className={`qt-mode-opt${!replace ? " is-on" : ""}${!currentCount ? " is-off" : ""}`}>
                  <input type="radio" name="qt-mode" checked={!replace} onChange={() => setReplace(false)} disabled={!currentCount} />
                  <span>Keep the current questions and add these after them</span>
                </label>
              </fieldset>
              {total > 10 && <p className="form-error">That makes {total} questions: a product can have at most 10. Choose to replace the current questions instead.</p>}
            </>
          )}
          {error && <p className="form-error" role="alert">{error}</p>}
        </div>
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- Save as a template */

export function SaveTemplateDialog({ product, onClose, onSaved }) {
  const categories = useCategories();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  // For this product's category by default; "" = every category
  const [categoryId, setCategoryId] = useState(product.category_id != null ? String(product.category_id) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      await createQuestionTemplate({ name: name.trim(), description: description.trim() || null, from_product_id: product.id,
        category_id: categoryId ? Number(categoryId) : null });
      onSaved(`Saved as the template “${name.trim()}”. Use it for future projects with Use existing question template.`);
    } catch (e) {
      setError(errorText(e, "The template couldn't be saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Save as question template" onClose={onClose}
      footer={(
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy || name.trim().length < 2 || overWords(description)}>{busy ? "Saving…" : "Save template"}</button>
        </>
      )}>
      <label className="field">
        <span className="field-label">Template name <span className="req" aria-hidden="true">*</span></span>
        <input className="input" value={name} maxLength={150} autoFocus placeholder="e.g. Snack taste test" onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="field">
        <span className="field-label">Category <span className="req" aria-hidden="true">*</span></span>
        <Select className="input" value={categoryId} aria-label="Category" onChange={(e) => setCategoryId(e.target.value)}>
          <option value="">{GENERAL}</option>
          {(categories || []).map((c) => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
        </Select>
        <span className="muted small">Offered first when setting the survey questions of this category's products.</span>
      </label>
      <label className="field">
        <span className="field-label">Description</span>
        <textarea className="input" rows={2} value={description} maxLength={5000} placeholder="Optional: when to use it" onChange={(e) => setDescription(e.target.value)} />
        <WordCounter value={description} />
      </label>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

/* ---------------------------------------------------------------- Create / edit a template */

const MAX_QUESTIONS = 10;
const CHOICE = { single_choice: [2, 8], multiple_choice: [2, 10] };

/** Question types: Master > Question type (with types added there), else the built-in ones. */
// Only the types in Master > Question type (nothing written in the code).
function typeChoices() {
  return masterOptions("QUESTION_TYPE").map((v) => ({ code: v.code, label: v.label, base: v.extra?.behaves_like || v.code }));
}

const blankQuestion = () => ({ text: "", question_type: "rating", options: [], required: true });

/** What is wrong with one question; "" when it can be saved. */
function questionProblem(q, base) {
  const text = q.text.trim();
  if (text.length < 5) return "Write the question (at least 5 characters).";
  const opts = q.options.map((o) => o.trim()).filter(Boolean);
  if (CHOICE[base]) {
    const [lo, hi] = CHOICE[base];
    if (opts.length < lo || opts.length > hi) return `Give ${lo} to ${hi} options.`;
    if (new Set(opts.map((o) => o.toLowerCase())).size !== opts.length) return "Options must be different from each other.";
  }
  if (base === "preference" && opts.length && opts.length !== 2) return "A preference question compares exactly two samples.";
  if (q.question_type === "other" && (q.type_label || "").trim().length < 2) return "Write the answer type, e.g. Age in years.";
  if (q.allow_other && opts.some((o) => /^others?$|^other:/i.test(o))) return "Remove “Other” from the options: it is added for you.";
  return "";
}

export function TemplateEditorDialog({ template = null, categories, defaultCategoryId = "", onClose, onSaved, onChanged }) {
  const types = typeChoices(); // read on every render: follows Master as soon as it loads or changes
  const baseOf = (code) => types.find((t) => t.code === code)?.base || code;
  const [name, setName] = useState(template?.name || "");
  const [description, setDescription] = useState(template?.description || "");
  const [categoryId, setCategoryId] = useState(template ? (template.category_id != null ? String(template.category_id) : "") : defaultCategoryId);
  const [questions, setQuestions] = useState(() => (template?.questions?.length
    ? template.questions.map((q) => ({ ...q, question_type: q.type_code || q.question_type, options: q.options || [], required: q.required !== false, allow_other: false }))
    : [blankQuestion()]));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Each question has its own Save: it saves the template and keeps the dialog open.
  const [savedId, setSavedId] = useState(template?.id ?? null);
  const [snap, setSnap] = useState(() => questions.map((q) => JSON.stringify(q)));
  const [justSaved, setJustSaved] = useState(null); // index of the question saved last
  const change = (i, patch) => setQuestions((qs) => qs.map((q, k) => (k === i ? { ...q, ...patch } : q)));
  const move = (i, d) => setQuestions((qs) => {
    const next = [...qs];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    return next;
  });
  const problems = questions.map((q) => questionProblem(q, baseOf(q.question_type)));
  const ready = name.trim().length >= 2 && questions.length > 0 && questions.length <= MAX_QUESTIONS
    && problems.every((p) => !p) && !overWords(description);
  const save = async (row = null) => {
    if (row != null && !ready) {
      const bad = problems.findIndex((p) => p);
      return setError(name.trim().length < 2 ? "Enter the template name before saving a question."
        : bad >= 0 ? `Fix question ${bad + 1} first: ${problems[bad]}` : "Fix the template before saving.");
    }
    setBusy(true);
    setError("");
    setJustSaved(null);
    const body = {
      name: name.trim(), description: description.trim() || null, category_id: categoryId ? Number(categoryId) : null,
      questions: questions.map((q) => {
        const base = baseOf(q.question_type);
        const opts = q.options.map((o) => o.trim()).filter(Boolean);
        return { text: q.text.trim(), question_type: q.question_type, required: q.required,
          ...(CHOICE[base] || (base === "preference" && opts.length) ? { options: opts } : {}),
          ...(q.report_role ? { report_role: q.report_role } : {}),
          ...(q.question_type === "other" ? { type_label: (q.type_label || "").trim() } : {}) };
      }),
    };
    try {
      const saved = savedId ? await updateQuestionTemplate(savedId, body) : await createQuestionTemplate(body);
      if (row == null) return onSaved(saved);
      setSavedId(saved?.id ?? savedId);
      setSnap(questions.map((q) => JSON.stringify(q)));
      setJustSaved(row);
      onChanged?.(saved);
    } catch (e) {
      setError(errorText(e, "The template couldn't be saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={template ? `Edit “${template.name}”` : "Add question template"} size="qte" icon="questions" onClose={onClose}
      footer={(
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" onClick={() => save()} disabled={!ready || busy}>{busy ? "Saving…" : savedId ? "Save Changes" : "Create Template"}</button>
        </>
      )}>
      <div className="qte-top">
        <label className="field">
          <span className="field-label">Template name <span className="req" aria-hidden="true">*</span></span>
          <input className="input" value={name} maxLength={150} autoFocus placeholder="e.g. Beverage taste test" onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="field">
          <span className="field-label">Category <span className="req" aria-hidden="true">*</span></span>
          <Select className="input" value={categoryId} aria-label="Category" onChange={(e) => setCategoryId(e.target.value)}>
            <option value="">{GENERAL}</option>
            {(categories || []).map((c) => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
          </Select>
        </label>
      </div>
      <label className="field">
        <span className="field-label">Description</span>
        <textarea className="input" rows={2} value={description} maxLength={5000} placeholder="Optional: when to use it" onChange={(e) => setDescription(e.target.value)} />
        <WordCounter value={description} />
      </label>
      <div className="qte-head">
        <strong>Questions <span className="muted small">({questions.length} of {MAX_QUESTIONS})</span></strong>
        <span className="qte-token-hint">
          Type <span className="qte-token">{"{product}"}</span> where the product's name should appear: it becomes e.g. “Masala Noodles”.
        </span>
      </div>
      <ol className="qte-list">
        {questions.map((q, i) => {
          const base = baseOf(q.question_type);
          const needsOptions = Boolean(CHOICE[base]) || base === "preference";
          return (
            <li key={i} className="qte-row">
              <div className="qte-row-main">
                <span className="qte-num" aria-hidden="true">{i + 1}</span>
                <input className="input" value={q.text} maxLength={500} placeholder="e.g. How would you rate the taste of {product}?"
                  aria-label={`Question ${i + 1}`} onChange={(e) => change(i, { text: e.target.value })} />
                <Select className="input qte-type" value={q.question_type} aria-label={`Question ${i + 1} type`}
                  onChange={(e) => change(i, { question_type: e.target.value, options: [], optionsText: undefined })}>
                  {types.map((t) => <option key={t.code} value={t.code}>{t.label}</option>)}
                  {/* A saved question keeps its type even if that type was later removed from Master. */}
                  {!types.some((t) => t.code === q.question_type) && (
                    <option value={q.question_type}>{TYPE[q.question_type] || q.question_type}</option>
                  )}
                </Select>
                <label className="qte-req"><input type="checkbox" checked={q.required} onChange={(e) => change(i, { required: e.target.checked })} /> Mandatory</label>
                <span className="qte-actions">
                  {justSaved === i && snap[i] === JSON.stringify(q) ? (
                    <span className="qte-saved" role="status">✓ Saved</span>
                  ) : (
                    <button type="button" className="btn btn-primary btn-sm qte-save" disabled={busy || !q.text.trim() || snap[i] === JSON.stringify(q)}
                      aria-label={`Save question ${i + 1}`} onClick={() => save(i)}>Save</button>
                  )}
                  <button type="button" className="icon-btn" aria-label="Move up" title="Move up" disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
                  <button type="button" className="icon-btn" aria-label="Move down" title="Move down" disabled={i === questions.length - 1} onClick={() => move(i, 1)}>↓</button>
                  <button type="button" className="icon-btn" aria-label="Remove question" title="Remove" disabled={questions.length === 1}
                    onClick={() => setQuestions((qs) => qs.filter((_, k) => k !== i))}>×</button>
                </span>
              </div>
              {needsOptions && (
                <input className="input qte-options" value={q.optionsText ?? q.options.join(", ")}
                  placeholder={base === "preference" ? "Sample A, Sample B" : "Options, separated by commas"}
                  aria-label={`Question ${i + 1} options`}
                  onChange={(e) => change(i, { optionsText: e.target.value, options: e.target.value.split(",") })} />
              )}
              {q.question_type === "other" && (
                <input className="input qte-options" maxLength={80} value={q.type_label || ""}
                  placeholder="Write the answer type, e.g. Age in years" aria-label={`Question ${i + 1} answer type`}
                  onChange={(e) => change(i, { type_label: e.target.value })} />
              )}
              {q.text.trim() && problems[i] && <p className="form-error small">{problems[i]}</p>}
            </li>
          );
        })}
      </ol>
      <button type="button" className="btn btn-secondary btn-sm" disabled={questions.length >= MAX_QUESTIONS}
        onClick={() => setQuestions((qs) => [...qs, blankQuestion()])}>+ Add Question</button>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

/* ---------------------------------------------------------------- Manage templates (page) */

export default function QuestionTemplatesPage() {
  const categories = useCategories();
  const [templates, setTemplates] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("all"); // all | general | category id
  const [editing, setEditing] = useState(null); // null | "new" | template
  const load = () => listQuestionTemplates()
    .then((d) => { setTemplates(d?.templates || []); setError(""); })
    .catch((e) => setError(errorText(e, "The question templates couldn't be loaded.")));
  useEffect(() => { load(); }, []);
  const matches = (t) => {
    const query = q.trim().toLowerCase();
    const inCat = cat === "all" || (cat === "general" ? t.category_id == null : String(t.category_id) === cat);
    return inCat && (!query || `${t.name} ${t.description || ""} ${t.category_name || ""}`.toLowerCase().includes(query));
  };
  const rows = (templates || []).filter(matches);
  const count = (key) => (templates || []).filter((t) => (key === "general" ? t.category_id == null : String(t.category_id) === key)).length;
  const remove = async (t) => {
    const ok = await confirmDialog({
      title: `Delete “${t.name}”?`, danger: true, confirmLabel: "Delete Template",
      message: "It is no longer offered when setting survey questions. Products that already use its questions keep them.",
    });
    if (!ok) return;
    try {
      await removeQuestionTemplate(t.id);
      load();
    } catch (e) {
      setError(errorText(e, "The template couldn't be deleted."));
    }
  };
  return (
    <section className="pc" aria-labelledby="qt-page-title">
      <div className="home-head">
        <div className="page-heading">
          <h1 id="qt-page-title">Question Templates</h1>
        </div>
      </div>
      <section className="panel home-products">
        <div className="table-toolbar qtp-toolbar">
          <input type="search" className="search" placeholder="Search templates" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search templates" />
          <Select className="input toolbar-select" value={cat} aria-label="Category" title="Category" onChange={(e) => setCat(e.target.value)}>
            <option value="all">{`All Categories (${(templates || []).length})`}</option>
            <option value="general">{`General (${count("general")})`}</option>
            {(categories || []).map((c) => <option key={c.id} value={String(c.id)}>{`${c.name} (${count(String(c.id))})`}</option>)}
          </Select>
          <button type="button" className="btn btn-primary qtp-add" onClick={() => setEditing("new")}>+ Add Template</button>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        {templates == null ? <p className="muted table-empty">Loading…</p> : rows.length === 0 ? (
          <div className="table-empty pc-empty-in">
            <strong>{templates.length ? "No templates match" : "No question templates yet"}</strong>
            <span className="muted">{templates.length ? "Choose another category or clear the search." : "Add a template for a category: its products' survey questions can start from it."}</span>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr><th scope="col">Template</th><th scope="col">Category</th><th scope="col">Questions</th><th scope="col">Updated</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th></tr>
              </thead>
              <tbody>
                {rows.map((t) => (
                  <tr key={t.id}>
                    <td><strong>{t.name}</strong>{t.description && <span className="cell-sub">{t.description}</span>}</td>
                    <td>{t.category_name ? <span className="status-chip is-act">{t.category_name}</span> : <span className="status-chip is-neutral">General</span>}</td>
                    <td>{t.question_count}</td>
                    <td className="muted">{t.updated_at ? new Date(t.updated_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—"}</td>
                    <td className="cell-action qt-row-actions">
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditing(t)}>Edit</button>{" "}
                      <button type="button" className="btn btn-sm btn-danger-ghost" onClick={() => remove(t)}>Delete</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {editing && (
        <TemplateEditorDialog template={editing === "new" ? null : editing} categories={categories}
          defaultCategoryId={cat !== "all" && cat !== "general" ? cat : ""}
          onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} onChanged={load} />
      )}
    </section>
  );
}
