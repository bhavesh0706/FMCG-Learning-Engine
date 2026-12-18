import SectionIcon from "./SectionIcon";
import MoreText from "./MoreText";
import { getSession } from "../services/auth";
import Breadcrumb from "./Breadcrumb";
import { idAfter, navigate, replacePath, useCurrentPath } from "../services/navHistory";
import { WordCounter, overWords } from "./WordLimit";
import { CostComparison, RecommendationsPanel } from "./RecipeEconomics";
import { ActionPlansSection } from "./ActionPlans";
import KpiIcon from "./KpiIcon";
import { fillMap, lovReady, lovValues, masterOptions, onLovLoaded, patchMap } from "../services/lov";
import { baseOf, inBase, toKg, unitCode, unitGroups, unitTable } from "../services/units";
import { AttachmentsCard, LegacyStepsCard, StandardsCard } from "./RecipeExtras";

// Price with up to 2 decimals; "—" when unknown (same as the old Costing table)
const money = (v) => formatMoney(v); // in the currency chosen in Master > Currency
import { useCallback, useEffect, useMemo, useState } from "react";
import { confirmDialog } from "./ConfirmDialog";
import Modal from "./Modal";
import {
  catalogError,
  createCategory,
  nextCategoryCode,
  createProduct,
  createQuestion,
  deleteCategoryPermanently,
  deleteProductPermanently,
  endProductRound,
  deleteProductRound,
  deleteRecipeVersion,
  getProductRounds,
  getRecipe,
  getRecipeVersions,
  listCategories,
  listProducts,
  listQuestions,
  removeQuestion,
  reorderQuestions,
  saveRecipe,
  updateCategory,
  updateProduct,
  updateQuestion,
  checkRecipeStandards,
} from "../services/catalogAdminApi";
import Select from "./Select";
import { Pager, paginate, usePageSize } from "./Pager";
import { canDo } from "../services/permissions";
import SetupImportDialog from "./SetupImport";
import { money as formatMoney, currencySymbol } from "../services/currency";

// The Import From Excel button is hidden for now; the import (dialog, API) still works.
const SHOW_EXCEL_IMPORT = false;

/*
  Catalog (admin)
    Overview: setup guide, category sidebar, products table
    Product page: Details · Recipe · Survey questions · Who can survey · Rounds
  Everything saves to the database and reaches the web survey and the mobile app at once.
*/

const listOf = (d, key) => (Array.isArray(d) ? d : Array.isArray(d?.[key]) ? d[key] : []);

// "3 hours ago" from an ISO time (UTC times end in Z).
function ago(iso) {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  const diff = (d.getTime() - Date.now()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  for (const [unit, secs] of [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]]) {
    if (Math.abs(diff) >= secs) return rtf.format(Math.round(diff / secs), unit);
  }
  return "just now";
}

const when = (iso) => {
  const d = iso ? new Date(iso) : null;
  return d && !Number.isNaN(d.getTime())
    ? d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : "—";
};

// The recipe was last changed by the organization (its portal) within the last 14 days.
const CLIENT_BADGE_DAYS = 14;
function clientRecipeChange(p) {
  const c = p?.recipe_change;
  if (!c || c.by_role !== "client" || !c.at) return null;
  return Date.now() - new Date(c.at).getTime() <= CLIENT_BADGE_DAYS * 86400000 ? c : null;
}

const TYPES = {
  rating: "Rating 1–5",
  yes_no: "Yes / No",
  single_choice: "Single choice (one answer)",
  multiple_choice: "Multiple choice (many answers)",
  preference: "Preference (Sample A vs B)",
  text: "Text answer",
};
const OPTION_TYPES = ["single_choice", "multiple_choice", "preference"];
// Question types added in Master: { code: built-in type it works like }. Filled from the lists.
const TYPE_BASE = {};
// The built-in type a question type (built-in or added in Master) behaves like.
const baseType = (code) => TYPE_BASE[code] || code;

const MIN_Q = 5;
const MAX_Q = 10;

function Notice({ notice, onClose }) {
  // Success messages ("Category updated.") are not shown: the change is visible on the page itself.
  if (!notice || notice.tone === "ok") return null;
  return (
    <div className={`catalog-notice is-${notice.tone}`} role={notice.tone === "error" ? "alert" : "status"}>
      <span>{notice.text}</span>
      <button type="button" className="icon-btn" aria-label="Dismiss" onClick={onClose}>×</button>
    </div>
  );
}

// Active = the product AND its category are switched on (an inactive category takes its products with it)
const isLive = (p) => Boolean(p.is_active) && p.category_active !== false;

function productStatus(p) {
  if (!isLive(p)) return { tone: "neutral", label: "Inactive" };
  if (p.question_count < MIN_Q) {
    const left = MIN_Q - p.question_count;
    return { tone: "warn", label: `Needs ${left} more ${left === 1 ? "question" : "questions"}` };
  }
  return { tone: "ok", label: "Ready for surveys" };
}

/* ---------------- Dialog ---------------- */

function CategoryDialog({ category, onClose, onSaved }) {
  const [name, setName] = useState(category?.name || "");
  const [description, setDescription] = useState(category?.description || "");
  // The category code is automatic: a new category gets the lowest free CAT-#### (shown here,
  // given by the server when it is saved); an existing category keeps its own.
  const [code, setCode] = useState(category?.project_id || "");
  useEffect(() => {
    if (category) return undefined;
    let alive = true;
    nextCategoryCode().then((d) => alive && setCode(d?.code || "")).catch(() => {});
    return () => { alive = false; };
  }, [category]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const valid = name.trim().length >= 2 && !overWords(description);

  const save = async () => {
    if (!valid) return;
    setBusy(true);
    setError("");
    try {
      const body = { name: name.trim(), description: description.trim() || null };
      const saved = category ? await updateCategory(category.id, body) : await createCategory(body);
      onSaved(saved, category ? "Category updated." : `Category "${saved.name}" created. Now add its products.`);
    } catch (err) {
      setError(catalogError(err, "The category couldn't be saved."));
      setBusy(false);
    }
  };

  return (
    <Modal
      title={category ? "Edit category" : "Add a category"}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={!valid || busy} onClick={save}>
            {busy ? "Saving…" : category ? "Save" : "Next"}
          </button>
        </>
      }
    >
      <label className="field">
        <span className="field-label">Category code</span>
        <input className="input" value={code} readOnly disabled aria-readonly="true" placeholder="CAT-0001" />
      </label>
      <label className="field">
        <span className="field-label">Category name <span className="req" aria-hidden="true">*</span></span>
        <input className="input" value={name} autoFocus placeholder="e.g. Beverages"
          onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } }} />
      </label>
      <label className="field">
        <span className="field-label">Description</span>
        <textarea className="input" rows={2} value={description} placeholder="Optional"
          onChange={(e) => setDescription(e.target.value)} />
        <WordCounter value={description} />
      </label>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

/* Product versions (= recipe versions), from the database: every saved version, with
   the latest one marked and the ones survey persons are collecting feedback on. */
function versionsOf(product) {
  const saved = product?.recipe_versions || [];
  const surveyed = new Map((product?.survey_versions || []).map((v) => [v.version, v]));
  return { saved, surveyed, latest: saved.length ? saved[saved.length - 1] : null };
}

function VersionsCell({ product }) {
  const { saved, surveyed, latest } = versionsOf(product);
  if (!saved.length) return <span className="muted">No recipe yet</span>;
  return (
    <span className="versions-cell">
      <span className="versions-count">{saved.length === 1 ? "1 Version" : `${saved.length} Versions`}</span>
      <span className="version-chips">
        {saved.map((v) => {
          const sv = surveyed.get(v);
          const tip = [`Version ${v}`, v === latest ? "latest recipe" : null,
            sv ? `surveyed in Survey${sv.rounds.length > 1 ? "s" : ""} ${sv.rounds.join(", ")}${sv.live ? " (collecting now)" : ""}` : "not surveyed yet"]
            .filter(Boolean).join(" · ");
          return (
            <span key={v} title={tip} tabIndex={0}
              className={`version-chip${v === latest ? " is-latest" : ""}${sv?.live ? " is-live" : ""}`}>
              v{v}
            </span>
          );
        })}
      </span>
    </span>
  );
}

export function ProductDialog({ categories, defaultCategoryId, lockCategory = false, onClose, onCreated, onNeedCategory, onBack = null }) {
  // Opened from inside a category: the product goes into that category only
  const active = categories.filter((c) => c.is_active && (!lockCategory || String(c.id) === String(defaultCategoryId)));
  const [form, setForm] = useState({
    category_id: defaultCategoryId || active[0]?.id || "",
    name: "",
    sku: "",
    description: "",
  });
  // The recipe version is automatic (the first saved recipe is v1), and survey targets,
  // dates and cities are set in each project's survey plans, not on the product.
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const valid = form.name.trim().length >= 2 && form.sku.trim().length > 0 && form.category_id && !overWords(form.description);

  // Survey questions and the recipe are added by the organization in its portal,
  // so a new product starts without them (the server refuses starting questions).

  if (!active.length) {
    return (
      <Modal title="Add a product" onClose={onClose} onBack={onBack}
        footer={<button type="button" className="btn btn-primary" onClick={onNeedCategory}>Add a category first</button>}>
        <p>Products belong to a category. Create a category first, e.g. "Food & Confectionery".</p>
      </Modal>
    );
  }

  const save = async () => {
    if (!valid) return;
    setBusy(true);
    setError("");
    try {
      const p = await createProduct({
        category_id: Number(form.category_id),
        name: form.name.trim(),
        sku: form.sku.trim() || null,
        description: form.description.trim() || null,
      });
      onCreated(p);
    } catch (err) {
      setError(catalogError(err, "The product couldn't be created."));
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Add a product"
      onClose={onClose}
      onBack={onBack}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={!valid || busy} onClick={save}>
            {busy ? "Creating…" : "Create product"}
          </button>
        </>
      }
    >
      <label className="field">
        <span className="field-label">Category <span className="req" aria-hidden="true">*</span></span>
        {lockCategory ? (
          // Opened from a category: the product goes into it (shown, not changeable)
          <input className="input" value={active[0]?.name || ""} disabled readOnly aria-readonly="true" />
        ) : (
          <Select className="input" value={form.category_id} onChange={set("category_id")}>
            {active.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
        )}
      </label>
      <label className="field">
        <span className="field-label">Product name <span className="req" aria-hidden="true">*</span></span>
        <input className="input" value={form.name} autoFocus placeholder="e.g. Aam (Mango) Jelly" onChange={set("name")} />
      </label>
      <label className="field">
        <span className="field-label">Product code <span className="req" aria-hidden="true">*</span></span>
        <input className="input" value={form.sku} placeholder="e.g. FOOD-AAM-JELLY" onChange={set("sku")} aria-required="true" />
      </label>
      <label className="field">
        <span className="field-label">Description</span>
        <textarea className="input" rows={2} value={form.description} placeholder="Pack size, variant… (optional)" onChange={set("description")} />
        <WordCounter value={form.description} />
      </label>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}


/* ================================================================
   Permanent deletion: type the name to confirm (no accidental clicks)
   ================================================================ */

function DeleteForeverDialog({ kind, name, details, onClose, onConfirm }) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const matches = typed.trim() === name.trim();
  const go = async () => {
    if (!matches) return;
    setBusy(true);
    setError("");
    try {
      await onConfirm();
    } catch (err) {
      setError(catalogError(err, `The ${kind} couldn't be deleted.`));
      setBusy(false);
    }
  };
  return (
    <Modal icon="delete"
      title={`Delete "${name}" permanently?`}
      subtitle="This can't be undone."
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-danger" disabled={!matches || busy} onClick={go}>
            {busy ? "Deleting…" : `Delete ${kind} permanently`}
          </button>
        </>
      }
    >
      <ul className="delete-forever-list">{details.map((d, i) => <li key={i}>{d}</li>)}</ul>
      <label className="field">
        <span className="field-label">Type <strong>{name}</strong> to confirm</span>
        <input className="input" value={typed} autoFocus autoComplete="off" spellCheck={false}
          onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); go(); } }} />
      </label>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}

/* ================================================================
   Page
   ================================================================ */

// "Round 2 · 6 of 30": the survey round collecting surveys now.
function LiveRoundChip({ round }) {
  if (!round) return null;
  return (
    <span className="round-chip is-live" title={`Survey ${round.number} is collecting responses (recipe v${round.recipe_version ?? "—"})`}>
      Survey {round.number} · {round.done} of {round.target}
    </span>
  );
}

// mode "organization" (its portal): adds and changes products and categories.
// mode "admin": reads the catalog and chooses who can survey each product; the server
// refuses admin catalog changes too (access.py ORG_CATALOG).
export default function CatalogPage({ openRequest = null, onOpenRound = null, mode = "admin" }) {
  const canManage = mode === "organization";
  const [categories, setCategories] = useState([]);
  const [products, setProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [categoryId, setCategoryId] = useState("all");
  const [productId, setProductId] = useState(null);
  const [startTab, setStartTab] = useState("details");
  const [openCount, setOpenCount] = useState(0); // new value = product page reopens on startTab
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = usePageSize("catalog");
  const [showInactive, setShowInactive] = useState(false);
  const [dialog, setDialog] = useState(null); // { type: "category" | "product", category? }
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [c, p] = await Promise.all([listCategories(true), listProducts(undefined, true)]);
      setCategories(listOf(c, "categories"));
      setProducts(listOf(p, "products"));
      setLoadError("");
    } catch (err) {
      setLoadError(catalogError(err, "The catalog couldn't be loaded."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const notify = useCallback((tone, text) => setNotice({ tone, text }), []);

  // Categories in sidebar order (inactive last). There is no "All products" view: the chosen
  // category is shown, or the first one when none is chosen yet (or it was deleted).
  const orderedCategories = useMemo(() => [...categories].sort((x, y) => Number(!x.is_active) - Number(!y.is_active)), [categories]);
  const selectedId = categories.some((c) => c.id === categoryId) ? categoryId : "all";
  const category = categories.find((c) => c.id === selectedId) || null;
  const product = products.find((p) => p.id === productId) || null;

  const activeProducts = products.filter(isLive);
  const readyCount = activeProducts.filter((p) => p.question_count >= MIN_Q && p.question_count <= MAX_Q).length;
  const recipeCount = activeProducts.filter((p) => p.has_recipe).length;

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return products
      .filter((p) => selectedId === "all" || p.category_id === selectedId)
      .filter((p) => showInactive || isLive(p)
        || (selectedId !== "all" && p.is_active && categories.find((c) => c.id === selectedId)?.is_active === false))
      .filter((p) => !q || `${p.name} ${p.sku || ""} ${p.category_name || ""}`.toLowerCase().includes(q))
      // newest product first (a new product shows at the top)
      .sort((a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0) || b.id - a.id);
  }, [products, selectedId, showInactive, query, categories]);
  // a new search, category or filter starts again on page 1
  useEffect(() => setPage(1), [selectedId, showInactive, query]);
  const { pages, current, pageRows, from, to } = paginate(visible, page, pageSize);

  const countIn = (cid) => products.filter((p) => p.category_id === cid && isLive(p)).length;

  const openProduct = useCallback((id, tab = "details") => {
    setStartTab(tab);
    setProductId(id);
    setOpenCount((n) => n + 1);
    window.scrollTo({ top: 0 });
  }, []);

  // Opened from elsewhere (e.g. the bell: "Recipe updated by a client" -> Recipe tab).
  useEffect(() => {
    if (openRequest?.productId) openProduct(openRequest.productId, openRequest.tab || "details");
  }, [openRequest, openProduct]);

  // The open product lives in the address (#/catalog/product/12[/recipe]), so opening one is a history
  // entry: browser Back / Forward and the app's Back button move between the list and products, and a
  // refresh or a link reopens it. #/catalog alone is the list.
  const path = useCurrentPath();
  useEffect(() => {
    const parts = path.split("/");
    if (parts[0] !== "catalog") return;
    const id = idAfter("catalog/product", path);
    const catId = idAfter("catalog/category", path);
    if (id != null) {
      if (id !== productId) openProduct(id, parts[3] || "details");
    } else if (catId != null) {
      // #/catalog/category/5: the list, filtered to that category (e.g. "Open Snacks Category")
      setCategoryId(catId);
      if (productId != null) setProductId(null);
    } else if (parts.length === 1 && productId != null) {
      setProductId(null);
    }
  }, [path]); // eslint-disable-line react-hooks/exhaustive-deps
  const showProduct = (id, tab = "details") => navigate(`catalog/product/${id}${tab !== "details" ? `/${tab}` : ""}`);
  const showList = () => navigate("catalog");

  const toggleCategory = async (c) => {
    if (c.is_active) {
      const ok = await confirmDialog({
        title: `Deactivate "${c.name}"?`,
        message: "Its products disappear from new surveys. Feedback already collected is kept, and you can reactivate it any time.",
        confirmLabel: "Deactivate",
        cancelLabel: "Keep",
        danger: true,
      });
      if (!ok) return;
    }
    try {
      await updateCategory(c.id, { is_active: !c.is_active });
      notify("ok", c.is_active ? `"${c.name}" deactivated.` : `"${c.name}" is active again.`);
      load();
    } catch (err) {
      notify("error", catalogError(err));
    }
  };

  // Setup guide: what's done and what's missing.
  const steps = [
    {
      done: categories.some((c) => c.is_active),
      title: "Categories",
      icon: "categories",
      tone: "brand",
      value: categories.filter((c) => c.is_active).length,
      text: categories.length ? "active categories" : "Group your products",
      action: canManage && canDo("fmcg.sa.category.create") && !categories.length ? { label: "Add category", run: () => setDialog({ type: "category" }) } : null,
    },
    {
      done: activeProducts.length > 0,
      title: "Products",
      icon: "products",
      tone: "teal",
      value: activeProducts.length,
      text: activeProducts.length ? "active products" : "Add what you want feedback on",
      action: canManage && canDo("fmcg.sa.product.create") && !activeProducts.length ? { label: "Add product", run: () => setDialog({ type: "product" }) } : null,
    },
    {
      done: activeProducts.length > 0 && readyCount === activeProducts.length,
      title: "Survey questions",
      icon: "questions",
      tone: "act",
      value: activeProducts.length ? readyCount : 0,
      of: activeProducts.length,
      text: activeProducts.length ? "products have survey questions" : "5–10 per product, added by the Super Admin",
      action: null,
    },
    {
      done: activeProducts.length > 0 && recipeCount === activeProducts.length,
      title: "Recipes",
      icon: "recipes",
      tone: "pos",
      value: activeProducts.length ? recipeCount : 0,
      of: activeProducts.length,
      text: activeProducts.length ? "products have a recipe" : "Added by the Super Admin",
      action: null,
    },
  ];
  const setupDone = steps.every((s) => s.done);

  const dialogs = (
    <>
      {dialog?.type === "category" && (
        <CategoryDialog
          category={dialog.category}
          onClose={() => setDialog(null)}
          onSaved={async (c, message) => {
            setDialog(null);
            setCategoryId(c.id);
            setProductId(null);
            await load();
            if ((!dialog.category || dialog.fromProduct) && canManage) {
              // Setup workflow: a new category goes straight on to its first product (category preselected).
              // Also when the category was reopened with Back from Add Product: saving returns to the product.
              notify("ok", dialog.fromProduct ? message : `Category "${c.name}" created. Now add its first product.`);
              setDialog({ type: "product", fromCategory: true });
            } else {
              notify("ok", message);
            }
          }}
        />
      )}
      {dialog?.type === "import" && (
        <SetupImportDialog onClose={() => setDialog(null)} onImported={() => load()} />
      )}
      {dialog?.type === "delete-category" && (
        <DeleteForeverDialog
          kind="category"
          name={dialog.category.name}
          details={["It has no products, so no products, surveys or feedback are affected."]}
          onClose={() => setDialog(null)}
          onConfirm={async () => {
            const name = dialog.category.name;
            await deleteCategoryPermanently(dialog.category.id);
            setDialog(null);
            setCategoryId("all");
            await load();
            notify("ok", `"${name}" was permanently deleted.`);
          }}
        />
      )}
      {dialog?.type === "product" && (
        <ProductDialog
          categories={categories}
          products={products}
          defaultCategoryId={selectedId !== "all" ? selectedId : undefined}
          lockCategory={selectedId !== "all"}
          onClose={() => setDialog(null)}
          onNeedCategory={() => setDialog({ type: "category" })}
          // Back: return to the popup of the category this product goes into (to check or change it)
          // Only when Add Product followed Add Category (or Back → Save of it); not from an existing category's Add Product
          onBack={dialog.fromCategory && categories.some((c) => String(c.id) === String(selectedId))
            ? () => setDialog({ type: "category", category: categories.find((c) => String(c.id) === String(selectedId)), fromProduct: true })
            : null}
          onCreated={async (p) => {
            setDialog(null);
            if (canManage) {
              // Setup workflow: the new product opens in its own workspace, at its recipe standards (then the recipe)
              window.location.hash = `#/products/${p.id}/standards`;
              return;
            }
            await load();
            notify("ok", `"${p.name}" created.`);
            showProduct(p.id, "details");
          }}
        />
      )}
    </>
  );

  /* ---------------- Product page ---------------- */
  if (product) {
    const status = productStatus(product);
    return (
      <section className="catalog" aria-labelledby="product-title">
        <Breadcrumb items={[
          { label: "Categories", onClick: showList },
          { label: product.category_name || "Category", onClick: () => navigate(`catalog/category/${product.category_id}`) },
          { label: product.name },
        ]} />
        <header className="home-head product-head">
          <div className="page-heading">
            <h1 id="product-title">{product.name}</h1>
            <span className={`status-chip is-${status.tone}`}>{status.label}</span>
            <span className={`status-chip ${product.has_recipe ? "is-ok" : "is-neutral"}`}>
              {product.has_recipe ? `Recipe · ${product.recipe_ingredients ?? 0} ingredients` : "No recipe"}
            </span>
            {versionsOf(product).saved.length > 0 && (
              <span className="status-chip is-neutral" title="Each saved change to the recipe is a new product version">
                {versionsOf(product).saved.length === 1
                  ? <>1 Version (<span className="no-caps">v{versionsOf(product).latest}</span>)</>
                  : <>{versionsOf(product).saved.length} Versions: <span className="no-caps">{versionsOf(product).saved.map((v) => `v${v}`).join(", ")}</span></>}
              </span>
            )}
            {clientRecipeChange(product) && (
              <span className="status-chip is-act client-change-chip">
                Recipe updated by {clientRecipeChange(product).by_name || "the Super Admin"} · {ago(clientRecipeChange(product).at)}
              </span>
            )}
            <LiveRoundChip round={product.live_round} />
          </div>
        </header>
        <Notice notice={notice} onClose={() => setNotice(null)} />
        <ProductPage key={`${product.id}-${openCount}`} product={product} categories={categories} startTab={startTab} onChanged={load} notify={notify}
          onOpenRound={onOpenRound} mode={mode} onOpenCategory={() => navigate(`catalog/category/${product.category_id}`)}
          onDeleted={async (name) => {
            setProductId(null);
            replacePath("catalog"); // the deleted product's address leaves the history
            await load();
            notify("ok", `"${name}" was permanently deleted.`);
          }} />
        {dialogs}
      </section>
    );
  }

  /* ---------------- Overview ---------------- */
  return (
    <section className="catalog" aria-labelledby="catalog-title">
      <Breadcrumb items={[{ label: "Categories" }]} />
      <header className="home-head">
        <div className="page-heading">
          <h1 id="catalog-title">Categories</h1>
        </div>
        <div className="catalog-head-actions">
          {/* The category whose products are listed below (inactive ones last, marked Inactive) */}
          {orderedCategories.length > 0 && (
            <Select className="input catalog-category-select" value={selectedId === "all" ? "all" : String(selectedId)} aria-label="Select Category" title="Select Category"
              onChange={(e) => { const c = categories.find((x) => String(x.id) === e.target.value); setCategoryId(c ? c.id : "all"); }}>
              <option value="all">All Categories</option>
              {orderedCategories.map((c) => (
                <option key={c.id} value={String(c.id)} className={c.is_active ? "" : "is-inactive-option"}>{c.is_active ? `${c.name} (${countIn(c.id)})` : `${c.name} (Inactive)`}</option>
              ))}
            </Select>
          )}
          {canManage && (
            <>
              {canDo("fmcg.sa.category.create") && (
                <button type="button" className="btn btn-secondary btn-category-add" onClick={() => setDialog({ type: "category" })}>
                  + Add category
                </button>
              )}
              {/* Excel bulk setup (Super Admin), beside the manual Add buttons: api/setup_import.py */}
              {/* Hidden for now (the import itself still works): set SHOW_EXCEL_IMPORT to true to show it again. */}
              {SHOW_EXCEL_IMPORT && getSession()?.user?.role === "client" && canDo("fmcg.sa.setup.import") && (
                <button type="button" className="btn btn-secondary btn-excel-import" onClick={() => setDialog({ type: "import" })}>
                  Import From Excel
                </button>
              )}
            </>
          )}
        </div>
      </header>

      <Notice notice={notice} onClose={() => setNotice(null)} />
      {loadError && (
        <div className="catalog-notice is-error" role="alert">
          <span>{loadError}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={load}>Try again</button>
        </div>
      )}

      {!loading && (
        <section className={`setup-guide${setupDone ? " is-done" : ""}`} aria-label="Categories setup">
          {steps.map((st) => (
            <div key={st.title} className={`setup-step kpi-card tone-${st.tone}${st.done ? " is-done" : ""}`}>
              <KpiIcon name={st.icon} />
              <div className="setup-text">
                <strong className="kpi-title">
                  {st.title}
                  {!st.done && <span className="kpi-state">To do</span>}
                </strong>
                <span className="kpi-number">
                  {st.value}
                  {st.of ? <small> of {st.of}</small> : null}
                </span>
                <span>{st.text}</span>
                {st.action && (
                  <button type="button" className="link-btn" onClick={st.action.run}>{st.action.label} →</button>
                )}
              </div>
            </div>
          ))}
        </section>
      )}

      <div className="catalog-layout is-single">

        <section className="panel catalog-main" aria-labelledby="products-title">
          <div className="catalog-main-head">
            <div>
              <h2 className="panel-title" id="products-title">{category ? category.name : "All products"}</h2>
              {category?.project_id && <p className="muted">Category code: {category.project_id}</p>}
              {category?.description ? <MoreText className="muted" text={category.description} /> : category ? (
                <p className="muted">{`${countIn(category.id)} active products`}</p>
              ) : null}
            </div>
            {category && canManage && (
              <div className="catalog-main-actions">
                {/* An empty category shows its own Add product box below instead */}
                {category.is_active && (visible.length > 0 || query) && canDo("fmcg.sa.product.create") && (
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => setDialog({ type: "product" })}>+ Add product</button>
                )}
                {canDo("fmcg.sa.category.edit") && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setDialog({ type: "category", category })}>Edit category</button>
                )}
                {canDo("fmcg.sa.category.deactivate") && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => toggleCategory(category)}>
                    {category.is_active ? "Deactivate category" : "Reactivate category"}
                  </button>
                )}
                {!category.is_active && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={products.some((p) => p.category_id === category.id)}
                    title={
                      products.some((p) => p.category_id === category.id)
                        ? "Move its products to another category, or delete products created by mistake, first"
                        : "Delete this category permanently"
                    }
                    onClick={() => setDialog({ type: "delete-category", category })}
                  >
                    Delete category permanently
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="table-toolbar">
            <input type="search" className="search" placeholder="Search products or product codes" value={query}
              onChange={(e) => setQuery(e.target.value)} aria-label="Search products" />
            {/* Admin: include the category's inactive products in the list */}
            {!canManage && (
              <label className="switch-pill">
                <input type="checkbox" role="switch" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
                <span className="sp-track" aria-hidden="true"><span className="sp-knob" /></span>
                Show Inactive Products
              </label>
            )}
          </div>

          {loading ? (
            <p className="muted table-empty">Loading…</p>
          ) : visible.length === 0 ? (
            <div className="catalog-empty">
              <strong>{query ? "No products match your search" : category ? `No products in ${category.name} yet` : "No products yet"}</strong>
              <p>{query ? "Try a different name or product code." : canManage
                ? "Add a product to start collecting feedback on it."
                : "The Super Admin adds products in their portal."}</p>
              {!query && canManage && canDo("fmcg.sa.product.create") && (!category || category.is_active) && (
                <button type="button" className="btn btn-primary" onClick={() => setDialog({ type: "product" })}>+ Add product</button>
              )}
            </div>
          ) : (
            <div className="table-wrap catalog-table-wrap">
              <table className="data-table catalog-table">
                <caption className="visually-hidden">Products</caption>
                <thead>
                  <tr>
                    {selectedId === "all" && <th scope="col" className="col-category">Category</th>}
                    <th scope="col">Product</th>
                    <th scope="col">Survey questions</th>
                    <th scope="col">Recipe</th>
                    <th scope="col" title="Each saved change to the recipe is a new product version">Versions</th>
                    <th scope="col">Status</th>
                    <th scope="col"><span className="visually-hidden">Open</span></th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((p) => {
                    const st = productStatus(p);
                    return (
                      <tr key={p.id} className={`is-clickable${isLive(p) ? "" : " is-pending"}`} onClick={() => showProduct(p.id)}>
                        {selectedId === "all" && <td className="col-category">{p.category_name}</td>}
                        <td>
                          <div className="cell-product">
                            <button type="button" className="row-link" onClick={(e) => { e.stopPropagation(); showProduct(p.id); }}>
                              {p.name}
                            </button>
                            <span>{p.sku || "No product code"}</span>
                          </div>
                        </td>
                        <td>
                          <div className="cell-progress">
                            <div className="mini-progress" aria-hidden="true">
                              <span style={{ width: `${Math.min(100, (p.question_count / MIN_Q) * 100)}%` }} />
                            </div>
                            <span className="cell-progress-text">{p.question_count}</span>
                          </div>
                        </td>
                        <td>
                          {p.has_recipe ? (
                            <span className="recipe-cell">
                              <span className="recipe-yes">✓ {p.recipe_steps} {p.recipe_steps === 1 ? "Step" : "Steps"}</span>
                              {clientRecipeChange(p) && (
                                <span className="client-change-badge" title="The Super Admin changed the recipe (a new version)">
                                  Updated by {clientRecipeChange(p).by_name || "the Super Admin"} · {ago(clientRecipeChange(p).at)}
                                </span>
                              )}
                            </span>
                          ) : (
                            <span className="muted" title="Recipes are added by the Super Admin in their portal">
                              Added by the organization
                            </span>
                          )}
                        </td>
                        <td><VersionsCell product={p} /></td>
                        <td>
                          <span className="status-stack">
                            <span className={`status-chip is-${st.tone}`}>{st.label}</span>
                            <LiveRoundChip round={p.live_round} />
                          </span>
                        </td>
                        <td className="cell-action"><span className="row-chevron" aria-hidden="true">›</span></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {visible.length > 0 && (
            <Pager label="Product pages" total={visible.length} from={from} to={to} current={current} pages={pages}
              pageSize={pageSize} onPageSize={(n) => { setPageSize(n); setPage(1); }} onPage={setPage} />
          )}
        </section>
      </div>
      {dialogs}
    </section>
  );
}

/* ================================================================
   Product page: Details · Survey questions · Recipe
   ================================================================ */

// Recipes and survey questions are managed (and shown) only in the organization's
// portal: the Super Admin's survey questions are final, so the admin product page has
// no Recipe or Survey questions tab.
const ADMIN_PRODUCT_TABS = ["details", "access", "rounds"];

function ProductPage({ product, categories, startTab, onChanged, notify, onDeleted, onOpenRound, mode = "admin", onOpenCategory }) {
  const canManage = mode === "organization";
  const [tab, setTab] = useState(canManage ? "details" : ADMIN_PRODUCT_TABS.includes(startTab) ? startTab : "details");
  // The organization edits the product here; its recipe, survey questions and rounds
  // are on its Products page. Admins: read-only details, Who can survey, Rounds.
  const tabs = canManage
    ? [["details", "Product Details"]]
    : [
        ["details", "Product Details"],
        ["access", "Survey team"],
        ["rounds", product.live_round ? `Survey runs · Survey ${product.live_round.number} live` : "Survey runs"],
      ];
  return (
    <>
      <div className="product-tabs" role="tablist" aria-label="Product">
        {tabs.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "is-on" : ""} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>
      <section className="panel product-panel">
        {tab === "details" && (
          <DetailsTab product={product} categories={categories} onChanged={onChanged} notify={notify} onDeleted={onDeleted} onOpenCategory={onOpenCategory} readOnly={!canManage || !canDo("fmcg.sa.product.edit")} />
        )}
        {tab === "access" && (
          <>
            <p className="alert alert-info" role="note">
              Survey teams are allocated in <strong>Projects</strong>: open the project of this product's recipe, then choose
              Allocate team on each survey plan. This page shows the teams only.
            </p>
            <ActionPlansSection productId={product.id} role="admin" readOnly />
          </>
        )}
        {tab === "rounds" && <RoundsTab product={product} notify={notify} onChanged={onChanged} onOpenRound={onOpenRound} />}
      </section>
    </>
  );
}

function DetailsTab({ product, categories, onChanged, notify, onDeleted, readOnly = false, onOpenCategory }) {
  // The product is switched on but its category is off: the category decides, so say that (not "reactivate product")
  const categoryOff = Boolean(product.is_active) && (product.category_active === false
    || categories.find((c) => c.id === product.category_id)?.is_active === false);
  const categoryName = categories.find((c) => c.id === product.category_id)?.name || product.category_name || "its category";
  const [deleting, setDeleting] = useState(false);
  const [form, setForm] = useState({
    category_id: product.category_id,
    name: product.name || "",
    sku: product.sku || "",
    description: product.description || "",
  });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  const save = async () => {
    setBusy(true);
    try {
      await updateProduct(product.id, {
        category_id: Number(form.category_id),
        name: form.name.trim(),
        sku: form.sku.trim() || null,
        description: form.description.trim() || null,
      });
      notify("ok", "Product saved.");
      onChanged();
    } catch (err) {
      notify("error", catalogError(err, "The product couldn't be saved."));
    } finally {
      setBusy(false);
    }
  };

  const toggleActive = async () => {
    if (product.is_active) {
      const ok = await confirmDialog({
        title: `Deactivate "${product.name}"?`,
        message: "It disappears from new surveys. Feedback already collected and its reports are kept.",
        confirmLabel: "Deactivate",
        cancelLabel: "Keep",
        danger: true,
      });
      if (!ok) return;
    }
    try {
      await updateProduct(product.id, { is_active: !product.is_active });
      notify("ok", product.is_active ? "Product deactivated." : "Product is active again.");
      onChanged();
    } catch (err) {
      notify("error", catalogError(err));
    }
  };

  return (
    <div className="catalog-fields details-form" data-enter-scope>
      {categoryOff && (
        <div className="catalog-hint is-warn category-off-note" role="note">
          <span>
            The <strong>{categoryName}</strong> category is inactive, so this product is inactive too. It is hidden from
            new surveys until the category is reactivated. Its surveys, recipe and reports are kept.
          </span>
          {onOpenCategory && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onOpenCategory}>Open {categoryName} Category</button>
          )}
        </div>
      )}
      {!product.is_active && (
        <p className={`catalog-hint ${(product.survey_count ?? 0) > 0 ? "is-warn" : ""}`}>
          {(product.survey_count ?? 0) > 0
            ? `This product is inactive. It has ${product.survey_count} ${product.survey_count === 1 ? "survey" : "surveys"}, so it can't be deleted: that would remove customers' feedback. It stays hidden from new surveys.`
            : "This product is inactive and has no surveys. If it was created by mistake, you can delete it permanently."}
        </p>
      )}
      {deleting && (
        <DeleteForeverDialog
          kind="product"
          name={product.name}
          details={[
            `${product.question_count || 0} survey questions${product.has_recipe ? ", its recipe" : ""} and its executive assignments are deleted with it.`,
            "It has no surveys, so no customer feedback is affected.",
          ]}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            await deleteProductPermanently(product.id);
            setDeleting(false);
            onDeleted?.(product.name);
          }}
        />
      )}
      {readOnly && (
        <p className="catalog-hint" role="note">
          Products are added and changed by the Super Admin in their portal. You'll get a notification for every change.
        </p>
      )}
      {!readOnly && product.live_round && (
        <p className="recipe-lock-bar details-lock" role="note">
          🔒 Survey {product.live_round.number} is collecting responses, so the product name, code and description are locked. They unlock when the survey ends.
        </p>
      )}
      <fieldset className="catalog-fieldset" disabled={readOnly || Boolean(product.live_round)}>
      <div className="catalog-row">
        <label className="field">
          <span className="field-label">Product name <span className="req" aria-hidden="true">*</span></span>
          <input className="input" value={form.name} onChange={set("name")} />
        </label>
        <label className="field">
          <span className="field-label">Category</span>
          {/* Fixed: a product stays in the category it was created in (the server refuses a move). */}
          <input className="input" value={categories.find((c) => c.id === product.category_id)?.name || product.category_name || ""}
            disabled readOnly title="A product's category can't be changed" />
        </label>
      </div>
      <label className="field">
        <span className="field-label">Product code <span className="req" aria-hidden="true">*</span></span>
        <input className="input" value={form.sku} onChange={set("sku")} placeholder="e.g. FOOD-AAM-JELLY" aria-required="true" />
      </label>
      <label className="field">
        <span className="field-label">Description</span>
        <textarea className="input" rows={3} value={form.description} onChange={set("description")} placeholder="Pack size, variant, target customers…" />
        <WordCounter value={form.description} />
      </label>
      </fieldset>
      {!readOnly && (
      <div className="details-actions">
        <span className="details-actions-left">
          {!categoryOff && (
          <button type="button" className="btn btn-secondary danger-outline" onClick={toggleActive}>
            {product.is_active ? "Deactivate product" : "Reactivate product"}
          </button>
          )}
          {!product.is_active && (product.survey_count ?? 0) === 0 && (
            <button type="button" className="btn btn-danger" onClick={() => setDeleting(true)}>
              Delete permanently
            </button>
          )}
        </span>
        {!product.live_round && (
        <button type="button" className="btn btn-primary" disabled={busy || form.name.trim().length < 2 || !String(form.sku || "").trim() || overWords(form.description)} onClick={save}>
          {busy ? "Saving…" : "Save changes"}
        </button>
        )}
      </div>
      )}
    </div>
  );
}

/* ---------------- Questions ---------------- */

const emptyQuestion = { text: "", question_type: "rating", options: "", required: true, report_role: "", type_label: "", allow_other: false };
// Choice types that can also offer "Other (please specify)" to the respondent.
const OTHER_OPTION_TYPES = ["single_choice", "multiple_choice"];

// How a question feeds the client summary of the consolidated report.
const REPORT_ROLES = {
  preference: { label: "Product preference", hint: "This product vs the alternative. Put this product as the FIRST option.", types: ["single_choice", "yes_no", "preference"] },
  price: { label: "Price willingness", hint: "Price points as options, e.g. 3 ghc, 4 ghc, 5 ghc.", types: ["single_choice"] },
  score: { label: "Overall score", hint: "1–5 rating, or options from lowest to highest, e.g. 7 marks … 10 marks.", types: ["rating", "single_choice"] },
  improvement: { label: "Improvement areas", hint: "What customers would change.", types: ["single_choice", "text"] },
  purchase_intent: { label: "Purchase intent", hint: "Would they buy it? Put the positive answer first.", types: ["yes_no", "single_choice"] },
  ease: { label: "Ease of use / preparation", hint: "How easy it was to use or prepare.", types: ["rating", "yes_no", "single_choice"] },
};

// Labels from the database lists (LOV QUESTION_TYPE, REPORT_ROLE) once loaded; the values above are the fallback.
onLovLoaded(() => {
  // Every active Question type in Master, built-in and added (with the type it works like).
  fillMap(TYPES, "QUESTION_TYPE");
  Object.keys(TYPE_BASE).forEach((k) => delete TYPE_BASE[k]);
  (lovValues("QUESTION_TYPE") || []).forEach((v) => { if (v.extra?.behaves_like) TYPE_BASE[v.code] = v.extra.behaves_like; });
  patchMap(REPORT_ROLES, "REPORT_ROLE", (role, v) => {
    role.label = v.label;
    if (v.extra?.hint) role.hint = v.extra.hint;
  });
});

// readOnly: the admin dashboard lists the questions but can't change them (the
// organization manages them in its portal; the server refuses admin changes too).
// snapshot: the questions an earlier survey asked (read-only, same layout as the current list).
export function QuestionsTab({ product, onChanged = () => {}, onNotice, readOnly: readOnlyProp = false, snapshot = null }) {
  const readOnly = readOnlyProp || Boolean(snapshot);
  const [questions, setQuestions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState(null); // { id|null, ...form }
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (snapshot) {
      setQuestions(snapshot);
      setLoading(false);
      return;
    }
    try {
      setQuestions(listOf(await listQuestions(product.id), "questions"));
    } catch (err) {
      onNotice({ tone: "error", text: catalogError(err, "Questions couldn't be loaded.") });
    } finally {
      setLoading(false);
    }
  }, [product.id, onNotice, snapshot]);

  useEffect(() => {
    load();
  }, [load]);

  const save = async () => {
    setBusy(true);
    const body = {
      text: editing.text.trim(),
      question_type: editing.question_type,
      required: editing.required,
      report_role: editing.report_role || null,
      type_label: editing.question_type === "other" ? (editing.type_label || "").trim() : null,
      allow_other: OTHER_OPTION_TYPES.includes(baseType(editing.question_type)) && Boolean(editing.allow_other),
      options: OPTION_TYPES.includes(baseType(editing.question_type))
        ? editing.options.split("\n").map((o) => o.trim()).filter(Boolean)
        : null,
    };
    try {
      if (editing.id) await updateQuestion(editing.id, body);
      else await createQuestion(product.id, body);
      setEditing(null);
      await load();
      onChanged();
      onNotice({ tone: "ok", text: editing.id ? "Question updated." : "Question added." });
    } catch (err) {
      // Shown in the form itself (e.g. the same question is already in the list)
      setEditing((e) => (e ? { ...e, error: catalogError(err, "The question couldn't be saved.") } : e));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (q) => {
    const ok = await confirmDialog({
      title: "Remove this question?",
      message: `"${q.text}" won't be asked in new surveys. Answers already collected are kept.`,
      confirmLabel: "Remove",
      cancelLabel: "Keep",
      danger: true,
    });
    if (!ok) return;
    try {
      await removeQuestion(q.id);
      await load();
      onChanged();
    } catch (err) {
      onNotice({ tone: "error", text: catalogError(err) });
    }
  };

  const move = async (index, dir) => {
    const ids = questions.map((q) => q.id);
    const j = index + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[index], ids[j]] = [ids[j], ids[index]];
    setQuestions((qs) => ids.map((id) => qs.find((q) => q.id === id)));
    try {
      await reorderQuestions(product.id, ids);
    } catch (err) {
      onNotice({ tone: "error", text: catalogError(err) });
      load();
    }
  };

  const count = questions.length;
  const editor = editing && (
    <div className="catalog-form question-form" data-enter-scope>
      <label className="field">
        <span className="field-label">Question <span className="req" aria-hidden="true">*</span></span>
        <input className="input" value={editing.text} autoFocus placeholder="e.g. How would you rate the mango taste?"
          onChange={(e) => setEditing({ ...editing, text: e.target.value })} />
      </label>
      <div className="catalog-row">
        <label className="field">
          <span className="field-label">Answer type</span>
          <Select className="input" value={editing.question_type} onChange={(e) => setEditing({ ...editing, question_type: e.target.value })}>
            {/* Only the types in Master > Question type (nothing written in the code). */}
            {masterOptions("QUESTION_TYPE").map((v) => <option key={v.code} value={v.code}>{v.label}</option>)}
            {!masterOptions("QUESTION_TYPE").some((v) => v.code === editing.question_type) && (editing.id || !lovReady()) && (
              <option value={editing.question_type}>{TYPES[editing.question_type] || editing.question_type}</option>
            )}
          </Select>
        </label>
        <label className="catalog-check">
          <input type="checkbox" checked={editing.required} onChange={(e) => setEditing({ ...editing, required: e.target.checked })} />
          Required
        </label>
      </div>
      <label className="field">
        <span className="field-label">Use in the client report as</span>
        <Select className="input" value={editing.report_role || ""}
          onChange={(e) => setEditing({ ...editing, report_role: e.target.value })}>
          <option value="">Not in the client summary (still in survey answers)</option>
          {Object.entries(REPORT_ROLES)
            // Only the roles in Master > Question report role (the saved one stays visible).
            .filter(([k]) => masterOptions("REPORT_ROLE").some((v) => v.code === k) || k === editing.report_role)
            .filter(([k, r]) => r.types.includes(baseType(editing.question_type)) || k === editing.report_role)
            .map(([k, r]) => <option key={k} value={k}>{r.label}</option>)}
        </Select>
        {editing.report_role && REPORT_ROLES[editing.report_role] && (
          <span className="field-hint">
            {REPORT_ROLES[editing.report_role].types.includes(baseType(editing.question_type))
              ? REPORT_ROLES[editing.report_role].hint
              : `${REPORT_ROLES[editing.report_role].label} needs a ${REPORT_ROLES[editing.report_role].types.map((t) => TYPES[t]).join(" or ")} question.`}
          </span>
        )}
      </label>
      {editing.question_type === "other" && (
        <label className="field">
          <span className="field-label">Write The Answer Type <span className="req" aria-hidden="true">*</span></span>
          <input className="input" maxLength={80} value={editing.type_label || ""} placeholder="e.g. Age in years, Favourite brand, Price paid"
            onChange={(e) => setEditing({ ...editing, type_label: e.target.value })} />
          <span className="field-hint">The respondent answers this question in their own words.</span>
        </label>
      )}
      {OPTION_TYPES.includes(baseType(editing.question_type)) && (
        <label className="field">
          <span className="field-label">
            {baseType(editing.question_type) === "preference"
              ? "The two samples (one per line; empty = Sample A and Sample B)"
              : baseType(editing.question_type) === "multiple_choice"
              ? "Options (2–10, one per line; customers can tick several)"
              : "Options (2–8, one per line)"}
          </span>
          <textarea className="input" rows={baseType(editing.question_type) === "preference" ? 2 : 4} value={editing.options}
            placeholder={baseType(editing.question_type) === "preference" ? "Sample A\nSample B" : "Too sweet\nJust right\nNot sweet enough"}
            onChange={(e) => setEditing({ ...editing, options: e.target.value })} />
        </label>
      )}
      {OTHER_OPTION_TYPES.includes(baseType(editing.question_type)) && (
        <label className="catalog-check">
          <input type="checkbox" checked={Boolean(editing.allow_other)} onChange={(e) => setEditing({ ...editing, allow_other: e.target.checked })} />
          Add An “Other (Please Specify)” Option: The Respondent Writes Their Own Answer
        </label>
      )}
      {editing.error && <p className="form-error" role="alert">{editing.error}</p>}
      <div className="catalog-form-actions">
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditing(null)}>Cancel</button>
        <button type="button" className="btn btn-primary btn-sm"
          disabled={busy || editing.text.trim().length < 5 || (editing.question_type === "other" && (editing.type_label || "").trim().length < 2)} onClick={save}>
          {busy ? "Saving…" : editing.id ? "Save question" : "Add question"}
        </button>
      </div>
    </div>
  );

  return (
    <div>
      <div className="tab-head">
        <div className="tab-intro">
          <strong>Survey questions</strong>
          {!snapshot && <p className="muted">Products need 5–10 questions.</p>}
        </div>
        {!readOnly && (
        <span className="tab-intro-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={count >= 10 || Boolean(editing)}
            title={count >= 10 ? "A product can have up to 10 questions" : undefined}
            onClick={() => setEditing({ id: null, ...emptyQuestion })}
          >
            + Add question
          </button>
        </span>
        )}
      </div>
      {readOnly && !snapshot && (
        <p className="catalog-hint managed-note" role="note">
          Survey questions are added and changed by the organization in its portal. Changes appear here and in the
          survey workflow straight away.
        </p>
      )}
      {editing && !editing.id && editor}
      {!snapshot && <p className={`catalog-hint ${count >= 5 && count <= 10 ? "is-ok" : "is-warn"}`}>
        {count} of 5–10 questions. {count < 5
          ? (readOnly ? `The Super Admin needs to add ${5 - count} more before it can be surveyed.` : `Add ${5 - count} more before it can be surveyed.`)
          : "Ready for surveys."}
      </p>}
      {loading ? (
        <p className="muted">Loading…</p>
      ) : (
        <ol className="question-admin-list">
          {questions.map((q, i) =>
            editing?.id === q.id ? (
              <li key={q.id}>{editor}</li>
            ) : (
              <li key={q.id}>
                <span className="question-num">{i + 1}</span>
                <div className="question-admin-text">
                  {/* A red star marks a mandatory question; optional ones have none (and the Optional tag) */}
                  <strong>{q.text}{q.required && <span className="req" title="Mandatory"> *<span className="visually-hidden"> (mandatory)</span></span>}</strong>
                  <span className="question-meta">
                    <span className={`qtype qtype-${q.question_type}`}>
                      {q.type_code === "other" && q.type_label ? `Other: ${q.type_label}` : TYPES[q.type_code] || TYPES[q.question_type] || q.type_code || q.question_type}
                      {q.allow_other ? " + Other" : ""}
                    </span>
                    {!q.required && <span className="qtag">Optional</span>}
                    {snapshot && q.still_asked === false && <span className="qtag">No longer asked</span>}
                    {q.report_role && REPORT_ROLES[q.report_role] && (
                      <span className="qtag is-report">Report: {REPORT_ROLES[q.report_role].label}</span>
                    )}
                    {q.options?.length ? <span className="muted qoptions">{q.options.join(" / ")}</span> : null}
                  </span>
                </div>
                {!readOnly && (
                <div className="question-admin-actions">
                  <button type="button" className="icon-btn" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
                  <button type="button" className="icon-btn" aria-label="Move down" disabled={i === count - 1} onClick={() => move(i, 1)}>↓</button>
                  <button type="button" className="link-btn"
                    onClick={() => setEditing({ id: q.id, text: q.text, question_type: q.type_code && TYPES[q.type_code] ? q.type_code : q.question_type, required: q.required, options: (q.options || []).join("\n"), report_role: q.report_role || "", type_label: q.type_label || "", allow_other: Boolean(q.allow_other) })}>
                    Edit
                  </button>
                  <button type="button" className="link-btn danger-link" onClick={() => remove(q)}>Remove</button>
                </div>
                )}
              </li>
            )
          )}
        </ol>
      )}

    </div>
  );
}

/* ---------------- Recipe ---------------- */

const blankIngredient = () => ({ name: "", quantity: "", unit: "kg", cost_per_kg: "", notes: "" });

/* Batch tolerance (the server checks the same: services/recipe_tools.batch_check).
   The ingredients weigh at least the batch size and at most a little more: each 100 kg band
   has its own %, a bigger batch a smaller % (but more kg). */
const TOLERANCE_BANDS = [[100, 2.0], [200, 1.8], [300, 1.6], [400, 1.5], [500, 1.4], [600, 1.3], [700, 1.2], [800, 1.1], [900, 1.0], [1000, 0.9]];
const TOLERANCE_ABOVE = 0.8;
// Units and their factors: Other Master > Measurement unit (services/units.js), never listed here.

const kgText = (v) => String(Math.round(v * 1000) / 1000);

// Batch size: a whole number in a unit of Other Master > Measurement unit (batch_qty + batch_unit:
// "100 kg", "2 MT", "500 L"), worked out in kg for the checks (1 L counts as 1 kg). Recipes saved
// before the unit have batch_kg (whole kg); older ones only the description, whose first weight
// counts ("100 kg batch = …"), as on the server.
export const batchKgOf = (r) => {
  const unit = String(r?.batch_unit || "").trim();
  const q = Number(r?.batch_qty);
  if (unit && q > 0) {
    const f = toKg(unit);
    return f ? Math.round(q * f * 1000) / 1000 : null;
  }
  const n = Number(r?.batch_kg);
  return Number.isInteger(n) && n > 0 ? n : null;
};
/** "100 kg", "2 MT": the batch size in its own unit. */
const batchAmount = (r) => {
  const unit = String(r?.batch_unit || "").trim();
  const q = Number(r?.batch_qty);
  if (unit && q > 0) return `${q} ${unit}`;
  return batchKgOf(r) ? `${batchKgOf(r)} kg` : "";
};
// The editor's batch fields from a saved recipe: its unit, or kg for recipes saved before units.
function batchFields(r, fallback = {}) {
  if (r?.batch_unit && Number(r?.batch_qty) > 0) return { batch_qty: String(r.batch_qty), batch_unit: r.batch_unit };
  const legacy = batchFromText(r?.batch_size);
  const kg = batchKgOf(r) || (Number.isInteger(legacy) && legacy > 0 ? legacy : null);
  return kg ? { batch_qty: String(kg), batch_unit: "kg" } : { batch_qty: fallback.batch_qty || "", batch_unit: fallback.batch_unit || "kg" };
}
function batchFromText(text, units = unitTable()) {
  for (const m of String(text || "").toLowerCase().replace(/,/g, "").matchAll(/(\d+(?:\.\d+)?)\s*(\p{L}+)/gu)) {
    const f = toKg(m[2], units);
    if (f !== undefined) return Number(m[1]) * f;
  }
  return null;
}
/** "100 kg · 100 kg batch = 200 packets of 500 ml" (either part may be missing). */
export const batchLabel = (r) => [batchAmount(r), String(r?.batch_size || "").trim()].filter(Boolean).join(" · ");
// The unsaved recipe of a product, kept until it is saved, discarded or the person signs out.
// localStorage (per signed-in person), so it works the same in every browser and every tab: a tab's
// sessionStorage is copied into new tabs by Chrome only, not by Safari or Firefox.
const DRAFT_PREFIX = "fmcg.draft.recipe.";
const draftKey = (id) => `${DRAFT_PREFIX}${getSession()?.user?.id || "anon"}.${id}`;
const readDraft = (id) => { try { return JSON.parse(localStorage.getItem(draftKey(id)) || "null"); } catch { return null; } };
const writeDraft = (id, draft) => {
  const had = Boolean(readDraft(id));
  try { if (draft) localStorage.setItem(draftKey(id), JSON.stringify(draft)); else localStorage.removeItem(draftKey(id)); } catch { /* storage off: no draft */ }
  // The setup bar and the project page block the next step while the recipe has unsaved changes.
  if (had !== Boolean(draft)) window.dispatchEvent(new Event(RECIPE_DRAFT_EVENT));
};
export const RECIPE_DRAFT_EVENT = "fmcg-recipe-draft";
// Products whose recipe has a section open for editing (Batch Size, Ingredients…) that wasn't saved yet,
// even when the typed values happen to equal the saved ones: the next step waits for its Save.
const openEditors = new Set();
const markEditing = (id, on) => {
  if (on === openEditors.has(id)) return;
  if (on) openEditors.add(id); else openEditors.delete(id);
  window.dispatchEvent(new Event(RECIPE_DRAFT_EVENT));
};
/** True while the product's recipe has unsaved changes (kept after a refresh) or a section open for editing. */
export const hasRecipeDraft = (id) => Boolean(id) && (Boolean(readDraft(id)) || openEditors.has(Number(id)));

/** The unit the batch is measured in: "L" for a batch in litres (L, mL, kL), else "kg" (as on the server). */
function batchBaseOf(recipe, units = unitTable()) {
  const unit = String(recipe?.batch_unit || "").trim();
  if (unit && Number(recipe?.batch_qty) > 0) return baseOf(unit, units) || "kg";
  if (Number(recipe?.batch_kg) > 0) return "kg";
  for (const m of String(recipe?.batch_size || "").toLowerCase().replace(/,/g, "").matchAll(/(\d+(?:\.\d+)?)\s*(\p{L}+)/gu)) {
    const b = baseOf(m[2], units);
    if (b) return b;
  }
  return "kg";
}

export function batchCheck(recipe) {
  const units = unitTable();
  const batch = batchKgOf(recipe) || batchFromText(recipe?.batch_size, units);
  const base = batchBaseOf(recipe, units); // every ingredient is counted in the batch's unit
  let total = 0, weighed = false;
  for (const ing of recipe?.ingredients || []) {
    const qty = Number(String(ing.quantity ?? "").replace(/,/g, "").match(/-?\d+(?:\.\d+)?/)?.[0]);
    // kg <-> L through the ingredient's density (Master > Ingredient)
    const amount = inBase(qty, unitOf(ing), base, ing.name, units);
    if (ing.name?.trim() && Number.isFinite(qty) && amount !== undefined) { total += amount; weighed = true; }
  }
  if (!batch || !weighed) return { checked: false, ok: true, message: "" };
  total = Math.round(total * 1000) / 1000; // whole grams: no floating-point dust (0.1 + 0.2)
  const band = TOLERANCE_BANDS.find(([limit]) => batch <= limit);
  const pct = band ? band[1] : TOLERANCE_ABOVE;
  const allowed = Math.round(batch * (1 + pct / 100) * 1000) / 1000;
  const short = Math.round(Math.max(0, batch - total) * 1000) / 1000;
  const over = Math.round(Math.max(0, total - allowed) * 1000) / 1000;
  const ok = !short && !over;
  const u = base;
  const bandText = band ? `batches up to ${band[0]} ${u}` : `batches over ${TOLERANCE_BANDS[TOLERANCE_BANDS.length - 1][0]} ${u}`;
  return {
    checked: true, ok, pct, batch, total, allowed, unit: u,
    message: ok
      ? `Ingredients total ${kgText(total)} ${u}: within the ${kgText(batch)} ${u} batch (up to ${kgText(allowed)} ${u} allowed, +${pct}%).`
      : short
        ? `Ingredients total ${kgText(total)} ${u}, ${kgText(short)} ${u} less than the ${kgText(batch)} ${u} batch. Add ${kgText(short)} ${u} (up to ${kgText(allowed)} ${u} is allowed), or change the batch size.`
        : `Ingredients total ${kgText(total)} ${u}, more than the ${kgText(batch)} ${u} batch allows: up to ${kgText(allowed)} ${u} (+${pct}% tolerance for ${bandText}). Reduce the quantities or change the batch size.`,
  };
}
const blankStep = () => ({ title: "", details: "", temperature: "", duration: "" });

// The quantity with its unit, as typed and shown in one field: "65 kg", "500 g"
const qtyText = (i) => [i.quantity, i.unit].filter((x) => String(x ?? "").trim() !== "").join(" ");
// A plain number with no unit counts as kg (batches are weighed in kg)
const unitOf = (i) => String(i.unit || "").trim().toLowerCase() || (Number.isFinite(parseFloat(String(i.quantity ?? "").replace(",", "."))) ? "kg" : "");

function amountOf(i) {
  const q = parseFloat(String(i.quantity || "").replace(",", "."));
  // In grams (Weight/Mass) or millilitres (Volume), from the unit's master factor; null when unknown.
  const u = unitTable()[unitOf(i)];
  return Number.isFinite(q) && u ? { kind: u.base === "L" ? "vol" : "mass", value: q * u.toKg * 1000 } : null;
}

// "30 min", "1 h", "1.5 hr", "45 sec" -> minutes; null when unclear.
// readOnly: the admin dashboard shows recipes but can't change them (the organization
// manages recipes in its portal; the server refuses admin changes too).
// snapshot: an earlier survey's recipe version (read-only, same layout as the current recipe).
export function RecipeTab({ product, onNotice, onSaved, readOnly: readOnlyProp = false, snapshot = null }) {
  const readOnlyBase = readOnlyProp || Boolean(snapshot);
  const [historyKey, setHistoryKey] = useState(0); // new value = version history reloads
  const [reloadKey, setReloadKey] = useState(0); // new value = the recipe is loaded again
  const [recipe, setRecipe] = useState(null);
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState({ batch: false, ingredients: false, steps: false });
  const units = unitGroups(); // ingredient units (Other Master > Measurement unit)
  // Costing, standards, attachments, earlier steps (from the server)
  const [extras, setExtras] = useState(null);
  // A version with consumer responses is locked: only "Add new recipe version" changes the recipe,
  // starting from the whole previous version. Before its first response it is corrected in place.
  const [newVersion, setNewVersion] = useState(false);
  // New version: what was decided about each consumer recommendation, and the approval needed when
  // the version breaks the cost limit or the minimum margin (checked again on the server)
  const [decisions, setDecisions] = useState([]);
  const [approve, setApprove] = useState(false);
  const decide = (r, d) => setDecisions((list) => (d
    ? [...list.filter((x) => x.change !== r.change), { change: r.change, ingredient: r.ingredient || "", decision: d, proposed_kg: r.proposed_kg ?? null }]
    : list.filter((x) => x.change !== r.change)));
  const applyRecommendation = (r) => setRecipe((rr) => ({
    ...rr,
    ingredients: rr.ingredients.map((i) => (String(i.name || "").trim().toLowerCase() === String(r.ingredient).toLowerCase()
      ? { ...i, quantity: String(+Number(r.proposed_kg).toFixed(3)), unit: "kg" } : i)),
  }));
  const locked = Boolean(extras?.version_locked) && !snapshot;
  const readOnly = readOnlyBase || (locked && !newVersion);
  // A save refused because the recipe doesn't meet its recipe standards: { message, failures }
  const [stdError, setStdError] = useState(null);
  // Done in the ingredients editor: checked against the recipe standards first (nothing is saved)
  const [doneCheck, setDoneCheck] = useState({ busy: false, failures: [], problem: "" });
  const finishIngredients = async () => {
    // Every row needs an ingredient and its quantity before the standards are checked.
    const rows = recipe.ingredients || [];
    const incomplete = rows.length === 0 || rows.some((i) => !String(i.name || "").trim() || !(parseFloat(String(i.quantity ?? "").replace(",", ".")) > 0));
    if (incomplete) {
      return setDoneCheck({ busy: false, failures: [],
        problem: rows.length === 0 ? "Add the recipe's ingredients, then click Save." : "Choose an ingredient and enter its quantity in every row, then click Save." });
    }
    // The ingredients must add up to the batch size (within its tolerance) before Done.
    const bc = batchCheck(recipe);
    if (bc.checked && !bc.ok) { setBatchWatch(true); return setDoneCheck({ busy: false, failures: [], problem: "" }); }
    setDoneCheck({ busy: true, failures: [], problem: "" });
    try {
      const res = await checkRecipeStandards(product.id, {
        ingredients: recipe.ingredients.filter((i) => String(i.name || "").trim()).map((i) => ({
          ...i, cost_per_kg: i.cost_per_kg === "" || i.cost_per_kg == null ? null : Number(String(i.cost_per_kg).replace(/,/g, "")),
        })),
        batch_kg: batchKgOf(recipe), batch_size: recipe.batch_size || null,
      });
      if (res.ok) {
        setDoneCheck({ busy: false, failures: [], problem: "" });
        setStdError(null);
        edit("ingredients", false);
      } else {
        setDoneCheck({ busy: false, failures: res.failed_standards || [], problem: res.problem || "" });
      }
    } catch (err) {
      setDoneCheck({ busy: false, failures: [], problem: catalogError(err, "The recipe couldn't be checked. Try again.") });
    }
  };
  const reloadExtras = () => getRecipe(product.id).then((d) => setExtras(d)).catch(() => {});
  // Batch Size › Save: checks the batch, then saves the recipe (the success message says which version).
  const [batchError, setBatchError] = useState("");
  // Once the batch-weight check has failed, its message follows every change live (and goes when it's fixed).
  const [batchWatch, setBatchWatch] = useState(false);
  const liveBatch = batchCheck(recipe);
  const batchLive = batchWatch && liveBatch.checked && !liveBatch.ok ? liveBatch.message : "";

  useEffect(() => {
    let alive = true;
    (snapshot ? Promise.resolve({ recipe: snapshot.recipe, standards: snapshot.standards, costing: snapshot.costing }) : getRecipe(product.id))
      .then((d) => {
        if (!alive) return;
        setExtras(d);
        const r = d?.recipe || {};
        // Older recipes have only kg, or only the text: its weight fills the box (in kg) when it is a whole number.
        const loaded = {
          ...batchFields(r),
          batch_size: r.batch_size || "",
          ingredients: (r.ingredients || []).map((i) => ({ ...blankIngredient(), ...i })),
          steps: (r.steps || []).map((x) => ({ ...blankStep(), ...x })),
          notes: r.notes || "",
          process: r.process || "",
        };
        const base = JSON.stringify(loaded);
        setSaved(base);
        // Unsaved changes from earlier in this session (another tab of the page, a reload):
        // restored only if the saved recipe hasn't changed since.
        const draft = snapshot ? null : readDraft(product.id);
        if (draft && draft.base === base && (!d?.version_locked || draft.newVersion)) {
          setRecipe(draft.recipe);
          setEditing(draft.editing || { batch: false, ingredients: false, steps: false });
          setNewVersion(Boolean(draft.newVersion));
          setDecisions(draft.decisions || []);
          onNotice({ tone: "ok", text: "Your unsaved recipe changes were restored. Save them, or Discard to undo." });
        } else {
          if (draft) writeDraft(product.id, null);
          setRecipe(loaded);
        }
      })
      .catch((err) => onNotice({ tone: "error", text: catalogError(err, "The recipe couldn't be loaded.") }));
    return () => {
      alive = false;
    };
  }, [product.id, onNotice, reloadKey, snapshot]);

  const dirty = useMemo(() => recipe && JSON.stringify(recipe) !== saved, [recipe, saved]);
  // A section open for editing holds the next step until it's saved (or discarded).
  const anyEditing = Boolean(editing.batch || editing.ingredients || editing.steps);
  useEffect(() => {
    if (snapshot) return undefined;
    // Only a real change holds the next step: a section just opened (nothing changed) doesn't.
    markEditing(Number(product.id), anyEditing && dirty);
    return () => markEditing(Number(product.id), false);
  }, [product.id, snapshot, anyEditing, dirty]);
  // Keep unsaved changes in this tab's session (until saved, discarded or sign-out).
  useEffect(() => {
    if (snapshot || !recipe || !saved) return;
    writeDraft(product.id, dirty || newVersion ? { base: saved, recipe, editing, newVersion, decisions } : null);
  }, [product.id, snapshot, recipe, saved, dirty, editing, newVersion, decisions]);
  if (!recipe) return <p className="muted">Loading recipe…</p>;

  // Recipe standards: the approved ingredients (empty = free typing) and those already in the recipe.
  const approvedList = extras?.approved_ingredients || [];
  const usedNames = new Set(recipe.ingredients.map((x) => String(x.name || "").trim().toLowerCase()).filter(Boolean));
  const dupNames = recipe.ingredients.map((x) => String(x.name || "").trim().toLowerCase()).filter((n, k, all) => n && all.indexOf(n) !== k);
  const setList = (key, i, field, value) => {
    if (key === "ingredients") setDoneCheck((d) => (d.failures.length || d.problem ? { busy: false, failures: [], problem: "" } : d));
    return setRecipe((r) => ({ ...r, [key]: r[key].map((row, k) => (k === i ? { ...row, [field]: value } : row)) }));
  };
  const addRow = (key) => setRecipe((r) => ({ ...r, [key]: [...r[key], key === "steps" ? blankStep() : blankIngredient()] }));
  // Recipe standards per ingredient (Usage % of the batch, Cost per KG): choosing an ingredient
  // fills its Quantity (batch size × Usage %, in the batch's unit) and Cost per KG. Both stay editable.
  const presetOf = (name) => (extras?.presets || []).find((p) => String(p.ingredient).trim().toLowerCase() === String(name || "").trim().toLowerCase());
  const batchFor = () => {
    const q = Number(recipe.batch_qty), u = String(recipe.batch_unit || "").trim();
    if (u && q > 0) return { qty: q, unit: u };
    const kg = batchKgOf(recipe);
    return kg ? { qty: kg, unit: "kg" } : null;
  };
  const pickIngredient = (i, name) => {
    setDoneCheck((d) => (d.failures.length || d.problem ? { busy: false, failures: [], problem: "" } : d));
    const p = presetOf(name), b = batchFor();
    setRecipe((r) => ({ ...r, ingredients: r.ingredients.map((row, k) => {
      if (k !== i) return row;
      const next = { ...row, name };
      if (p?.usage_pct != null && b) {
        next.quantity = String(+(b.qty * p.usage_pct / 100).toFixed(3));
        next.unit = b.unit;
      }
      if (p?.cost_per_kg != null) next.cost_per_kg = String(+Number(p.cost_per_kg).toFixed(2));
      return next;
    }) }));
  };
  const removeRow = (key, i) => setRecipe((r) => ({ ...r, [key]: r[key].filter((_, k) => k !== i) }));
  const edit = (part, on = true) => {
    setEditing((e) => ({ ...e, [part]: on }));
    // Start an empty list with one row to fill in.
    if (on && (part === "ingredients" || part === "steps") && !recipe[part].length) addRow(part);
  };

  const save = async () => {
    if (!batchCheck(recipe).ok || missing.length) return; // the bar below says why
    setBusy(true);
    try {
      const clean = {
        batch_qty: Number(recipe.batch_qty) || null, batch_unit: recipe.batch_unit || null, batch_kg: null,
        batch_size: recipe.batch_size.trim() || null,
        ingredients: recipe.ingredients.filter((i) => i.name.trim()).map((i) => ({
          ...i,
          cost_per_kg: i.cost_per_kg === "" || i.cost_per_kg == null ? null : Number(String(i.cost_per_kg).replace(/,/g, "")),
        })),
        steps: [], // no Steps in new versions (earlier versions keep theirs, read-only)
        notes: recipe.notes.trim() || null,
        process: (recipe.process || "").trim() || null,
      };
      const res = await saveRecipe(product.id, newVersion
        ? { ...clean, new_version: true, approve_financials: approve, recommendation_decisions: decisions } : clean);
      setNewVersion(false);
      setDecisions([]);
      setApprove(false);
      setStdError(null);
      if (res) setExtras(res);
      const next = { ...recipe, ingredients: clean.ingredients.map((i) => ({ ...i, cost_per_kg: i.cost_per_kg ?? "" })), steps: [] };
      setRecipe(next);
      setSaved(JSON.stringify(next));
      setEditing({ batch: false, ingredients: false, steps: false });
      setHistoryKey((k) => k + 1);
      onNotice({
        tone: "ok",
        text: res?.version == null ? "Nothing changed."
          : res.version_updated_in_place
            ? `Recipe v${res.version} updated (no consumer responses yet, so no new version).`
            : res.version > 1
              ? `Saved as recipe v${res.version}. Recipe v${res.version - 1} and its consumer feedback are kept as they were.`
              : `Recipe v${res.version} saved.`,
      });
      onSaved?.();
    } catch (err) {
      const d = err?.response?.data?.detail;
      if (err?.response?.status === 409 && d?.code === "recipe_standards_not_met") {
        // Not saved: the box above the save bar lists every standard the recipe doesn't meet
        setStdError({ message: d.message, failures: d.failed_standards || [] });
      } else {
        onNotice({ tone: "error", text: catalogError(err, "The recipe couldn't be saved.") });
      }
    } finally {
      setBusy(false);
    }
  };
  // Required for a complete recipe (the survey can't start without them; checked on the server too).
  // The production process (typed steps and / or files) is optional.
  const missing = [
    !batchKgOf(recipe) && "the batch size and its unit",
    !String(recipe.batch_size || "").trim() && "the batch description",
  ].filter(Boolean);
  const saveBatch = () => {
    if (!batchKgOf(recipe)) return setBatchError("Enter the batch size (a whole number) and its unit.");
    if (!String(recipe.batch_size || "").trim()) return setBatchError("Enter the batch description.");
    const bc = batchCheck(recipe);
    if (bc.checked && !bc.ok) { setBatchError(""); return setBatchWatch(true); }
    setBatchError("");
    return save();
  };
  const discard = () => {
    setBatchError("");
    setBatchWatch(false);
    setNewVersion(false);
    setDecisions([]);
    setApprove(false);
    setRecipe(JSON.parse(saved));
    setEditing({ batch: false, ingredients: false, steps: false });
    setStdError(null);
  };

  // Share of the batch, when every quantity is a weight (or every one a volume).
  const amounts = recipe.ingredients.map(amountOf);
  const kinds = new Set(amounts.filter(Boolean).map((a) => a.kind));
  const comparable = amounts.length > 0 && amounts.every(Boolean) && kinds.size === 1;
  const total = comparable ? amounts.reduce((n, a) => n + a.value, 0) : 0;
  const totalLabel = comparable ? (kinds.has("mass") ? (total >= 1000 ? `${+(total / 1000).toFixed(2)} kg` : `${+total.toFixed(1)} g`) : (total >= 1000 ? `${+(total / 1000).toFixed(2)} l` : `${+total.toFixed(1)} ml`)) : null;
  // Costing from the server (same numbers as before): matched to each ingredient by name
  const costing = extras?.costing;
  const costRows = costing?.ingredients || [];
  const hasCosting = (recipe?.ingredients || []).some((i) => (i.name || "").trim()); // always shown with ingredients
  const costByName = new Map(costRows.map((r) => [String(r.name || "").trim().toLowerCase(), r]));
  const costOf = (ing) => costByName.get(String(ing.name || "").trim().toLowerCase()) || null;
  // Unmet recipe standards (from Done, or a refused save), shown beside their ingredient in the
  // One Batch box; rules about the whole recipe (no ingredient) are shown at the top of the box.
  const unmet = doneCheck.failures.length ? doneCheck.failures : stdError && dirty && !readOnly ? stdError.failures : [];
  const unmetFor = (name) => unmet.filter((f) => f.ingredient && String(f.ingredient).trim().toLowerCase() === String(name || "").trim().toLowerCase());
  const unmetWhole = unmet.filter((f) => !f.ingredient || !recipe.ingredients.some((i) => String(i.name || "").trim().toLowerCase() === String(f.ingredient).trim().toLowerCase()));
  const unmetText = (f) => `${f.name}${f.reason || f.detail ? `: ${f.reason || f.detail}` : ""}`;
  // Live costing from the recipe on screen (also before it's saved):
  //   Cost in Use = Cost per KG × Usage % (the ingredient's share of the batch weight)
  //   recipe cost per kg = sum of Cost in Use; batch cost = sum of (kg × Cost per KG)
  const cpkOf = (ing) => {
    const v = parseFloat(String(ing.cost_per_kg ?? "").replace(",", "."));
    return Number.isFinite(v) && v >= 0 ? v : null;
  };
  const isMass = comparable && kinds.has("mass");
  const live = recipe.ingredients.map((ing, i) => {
    const cpk = cpkOf(ing);
    const usage = comparable && total ? amounts[i].value / total : null; // share of the batch, 0-1
    return { cpk, inUse: cpk != null && usage != null ? cpk * usage : null, kg: isMass ? amounts[i].value / 1000 : null };
  });
  const named = recipe.ingredients.filter((ing) => (ing.name || "").trim());
  const missingCosts = named.filter((ing) => cpkOf(ing) == null).length;
  const allCosted = named.length > 0 && missingCosts === 0;
  const round2 = (v) => Math.round(v * 100) / 100;
  const liveCostPerKg = allCosted && comparable ? round2(live.reduce((n, r) => n + (r.inUse || 0), 0)) : null;
  const liveBatchCost = allCosted && isMass ? round2(live.reduce((n, r) => n + (r.kg || 0) * (r.cpk || 0), 0)) : null;
  // The recipe cost is per one unit of the batch: per kg, or per L for a batch in litres.
  const costUnit = comparable ? (isMass ? "kg" : "L") : (costing?.batch_unit || "kg");
  // The ingredients' total in the batch's unit (kg <-> L through each ingredient's density), as the batch check counts it.
  const totalCheck = batchCheck(recipe);
  const totalQty = totalCheck.checked ? `${kgText(totalCheck.total)} ${totalCheck.unit}` : "";

  return (
    <div className="recipe" data-enter-scope>
      {dupNames.length > 0 && (
        <p className="form-error" role="alert">“{dupNames[0]}” is in the recipe twice: add each ingredient once.</p>
      )}
      {extras && !readOnly && (
        extras.standards_count > 0 ? (
          <p className="recipe-std-note is-ok">
            <strong>{extras.standards_count} recipe standard{extras.standards_count === 1 ? "" : "s"}</strong> {extras.standards_count === 1 ? "applies" : "apply"} to this product: the recipe is saved only when it meets {extras.standards_count === 1 ? "it" : "all of them"}.
          </p>
        ) : (
          <p className="recipe-std-note is-warn">
            <strong>No recipe standards yet.</strong> Set them first on the <strong>Recipe standards</strong> tab: the recipe is then saved only when it meets them.
          </p>
        )
      )}
      {readOnlyProp && !snapshot && (
        <p className="catalog-hint managed-note" role="note">
          Recipes are added and changed by the organization in its portal. Every saved change becomes a new version,
          listed below.
        </p>
      )}

      {/* ---- batch ---- */}
      {!readOnlyBase && locked && !newVersion && (
        <div className="callout org-callout recipe-lock-bar" role="status">
          <span className="lock-icon" aria-hidden="true">🔒</span><span><strong>Recipe v{extras?.latest_version} is locked:</strong> consumers have responded to it. To change the recipe, add a new version.</span>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => {
            setNewVersion(true);
            setEditing({ batch: true, ingredients: true, steps: false });
          }}>Add new recipe version</button>
        </div>
      )}
      {newVersion && (
        <div className="callout org-callout recipe-lock-bar is-new" role="status">
          <span><strong>New recipe v{(extras?.latest_version || 0) + 1}</strong>, starting from v{extras?.latest_version}: change what you need, then save.
            Recipe v{extras?.latest_version} and its feedback stay as they are.</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={discard}>Cancel</button>
        </div>
      )}
      {newVersion && <RecommendationsPanel productId={product.id} decisions={decisions} onDecide={decide} onApply={applyRecommendation} />}
      <section className="recipe-card rc-tone rc-batch">
        <header className="recipe-card-head">
          <div>
            <h3><SectionIcon name="batch" />Batch size <span className="req" title="Required">*</span></h3>
          </div>
          {!readOnly && !editing.batch && (
            // "Add" until a batch size is saved, then "Edit"
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => edit("batch")}>
              {batchLabel(JSON.parse(saved || "{}")) ? "Edit" : "Add batch size"}
            </button>
          )}
        </header>
        {editing.batch ? (
          <div className="batch-fields">
            <label className="field recipe-field">
              <span className="field-label">Batch size <span className="req" aria-hidden="true">*</span></span>
              <span className="batch-qty">
                <input className="input" value={recipe.batch_qty} autoFocus inputMode="numeric" pattern="[0-9]*" maxLength={7}
                  placeholder="e.g. 100" aria-label="Batch size" aria-describedby="batch-kg-hint"
                  // Whole numbers only: digits, no leading zero (no decimals, signs or fractions)
                  onChange={(e) => setRecipe({ ...recipe, batch_qty: e.target.value.replace(/\D/g, "").replace(/^0+/, "") })} />
                {/* The unit: Other Master > Measurement unit (Weight/Mass, Volume) */}
                <Select className="input" aria-label="Unit of the batch size" value={unitCode(recipe.batch_unit, units) || "kg"}
                  onChange={(e) => setRecipe({ ...recipe, batch_unit: e.target.value })}>
                  {units.flatMap(([cat, us]) => us.map(([code, label]) => (
                    <option key={`${cat}-${code}`} value={code} title={cat}>{code} · {label}</option>
                  )))}
                </Select>
              </span>
              <span className="field-hint" id="batch-kg-hint">
                Whole numbers: 100, 200 …{recipe.batch_unit && !["kg", "l"].includes(recipe.batch_unit.toLowerCase()) && batchKgOf(recipe) ? ` (= ${batchKgOf(recipe)} ${batchBaseOf(recipe)})` : ""}
              </span>
            </label>
            <div className="field recipe-field">
              <label className="field-label" htmlFor="batch-desc">Batch description <span className="req" aria-hidden="true">*</span></label>
              {/* Save sits right of the box, same top and height (the row stretches both) */}
              <div className="batch-desc-row">
                <input id="batch-desc" className="input" value={recipe.batch_size} maxLength={120} placeholder="e.g. 100 kg batch = 200 packets of 500 ml"
                  onChange={(e) => setRecipe({ ...recipe, batch_size: e.target.value })} />
                <button type="button" className="btn btn-primary" onClick={saveBatch} disabled={busy}>
                  {busy ? "Saving…" : "Save"}
                </button>
              </div>
            </div>
            {/* The live batch-weight message shows once: here, unless the ingredients box (which shows it) is open */}
            {(batchError || (!editing.ingredients && batchLive)) && <p className="form-error batch-error" role="alert">{batchError || batchLive}</p>}
          </div>
        ) : (
          batchLabel(recipe) ? (
            // Each part labelled, so "100 kg · 100kg" reads clearly
            <dl className="batch-view">
              {batchAmount(recipe) && (
                <div className="bv-tile is-size"><KpiIcon name="products" /><span><dt>Batch size</dt><dd>{batchAmount(recipe)}</dd></span></div>
              )}
              {String(recipe.batch_size || "").trim() && (
                <div className="bv-tile is-desc"><KpiIcon name="draft" /><span><dt>Description</dt><dd>{String(recipe.batch_size).trim()}</dd></span></div>
              )}
            </dl>
          ) : <p className="muted">Batch size not set yet.</p>
        )}
      </section>

      {/* ---- ingredients ---- */}
      <section className="recipe-card rc-tone rc-ingredients">
        <header className="recipe-card-head">
          <div>
            <h3><SectionIcon name="ingredients" />Ingredients for one batch <span className="count-badge">{recipe.ingredients.filter((i) => i.name.trim()).length}</span></h3>
          </div>
          <div className="recipe-card-actions">
            {!editing.ingredients && named.length > 0 && (
              <span className={`status-chip ${allCosted ? "is-ok" : "is-warn"}`}>
                {allCosted ? "Costing complete" : `${missingCosts} without a cost`}
              </span>
            )}
            {editing.ingredients && !readOnly && (
              // Checks the rows and closes the editor (the recipe itself is stored with Save Recipe)
              <button type="button" className="btn btn-primary btn-sm" onClick={finishIngredients} disabled={doneCheck.busy}>
                {doneCheck.busy ? "Checking…" : "Save"}
              </button>
            )}
            {!editing.ingredients && !readOnly && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => edit("ingredients")}>
                {recipe.ingredients.length ? "Edit ingredients" : "Add ingredients"}
              </button>
            )}
          </div>
        </header>

        {editing.ingredients ? (
          <div className="ing-edit">
            <div className="ing-edit-head" aria-hidden="true">
              <span>Ingredient</span><span>Quantity</span><span>UOM</span><span>{`Cost per KG (${currencySymbol()})`}</span><span>Purpose in the recipe</span><span />
            </div>
            {recipe.ingredients.map((ing, i) => (
              <div className="ing-edit-row" key={i}>
                {approvedList.length ? (
                  // Recipe standards list the approved ingredients: choose one; each only once per recipe.
                  <Select className="input" aria-label={`Ingredient ${i + 1}`} value={ing.name}
                    onChange={(e) => pickIngredient(i, e.target.value)}>
                    <option value="">Choose an ingredient</option>
                    {/* Only ingredients not yet in the recipe (and this row's own one). */}
                    {approvedList
                      .filter((n) => !usedNames.has(n.trim().toLowerCase()) || n.trim().toLowerCase() === ing.name.trim().toLowerCase())
                      .map((n) => <option key={n} value={n}>{n}</option>)}
                    {ing.name && !approvedList.some((n) => n.trim().toLowerCase() === ing.name.trim().toLowerCase()) && (
                      <option value={ing.name}>{ing.name} (not approved)</option>
                    )}
                  </Select>
                ) : (
                  <input className="input" aria-label={`Ingredient ${i + 1}`} placeholder="e.g. Sugar" value={ing.name}
                    onChange={(e) => setList("ingredients", i, "name", e.target.value)}
                    onBlur={(e) => { if (presetOf(e.target.value)) pickIngredient(i, e.target.value); }} />
                )}
                {/* Quantity and its unit (Other Master > Measurement unit: Weight/Mass or Volume) */}
                <>
                  <input className="input" aria-label={`Quantity of ingredient ${i + 1}`} inputMode="decimal" placeholder="e.g. 8" value={ing.quantity ?? ""}
                    onChange={(e) => setList("ingredients", i, "quantity", e.target.value.replace(/[^0-9.,]/g, ""))} />
                  <Select className="input" aria-label={`Unit of ingredient ${i + 1}`} value={unitCode(ing.unit, units) || "kg"}
                    onChange={(e) => setList("ingredients", i, "unit", e.target.value)}>
                    {units.flatMap(([cat, us]) => us.map(([code, label]) => (
                      <option key={`${cat}-${code}`} value={code} title={cat}>{code} · {label}</option>
                    )))}
                    {ing.unit && !units.some(([, us]) => us.some(([code]) => code === unitCode(ing.unit, units))) && (
                      <option value={ing.unit}>{ing.unit} (older unit)</option>
                    )}
                  </Select>
                </>
                <input className="input" aria-label="Cost per KG" inputMode="decimal" placeholder="e.g. 45" value={ing.cost_per_kg ?? ""}
                  onChange={(e) => setList("ingredients", i, "cost_per_kg", e.target.value.replace(/[^0-9.,]/g, ""))} />
                <input className="input" aria-label="Purpose" placeholder="e.g. Sweetness" value={ing.notes}
                  onChange={(e) => setList("ingredients", i, "notes", e.target.value)} />
                <button type="button" className="icon-btn danger" aria-label={`Remove ingredient ${i + 1}`} onClick={() => removeRow("ingredients", i)}>×</button>
                {unmetFor(ing.name).length > 0 && (
                  <p className="ing-unmet" role="alert">{unmetFor(ing.name).map(unmetText).join(" · ")}</p>
                )}
              </div>
            ))}
            <div className="recipe-edit-foot">
              {/* One row per approved ingredient: no more rows than the approved list holds */}
              {!(approvedList.length > 0 && (recipe.ingredients.length >= approvedList.length
                || approvedList.every((n) => usedNames.has(n.trim().toLowerCase())))) && (
                <button type="button" className="link-btn" onClick={() => addRow("ingredients")}>
                  + Add ingredient
                </button>
              )}
            </div>
            {!doneCheck.problem && !doneCheck.failures.length && batchLive && (
              <div className="std-failures done-check" role="alert"><strong>{batchLive}</strong></div>
            )}
            {(doneCheck.problem || doneCheck.failures.length > 0) && (
              <div className="std-failures done-check" role="alert">
                <strong>{doneCheck.problem || `The ingredients don't meet ${doneCheck.failures.length} recipe standard${doneCheck.failures.length === 1 ? "" : "s"}: change them, then click Save again.`}</strong>
                {unmetWhole.length > 0 && (
                  <ul>{unmetWhole.map((f) => <li key={f.rule_id || f.name}>{unmetText(f)}</li>)}</ul>
                )}
              </div>
            )}
          </div>
        ) : recipe.ingredients.length ? (
          <div className="table-wrap">
            <table className="data-table ing-table">
              <thead>
                <tr>
                  <th scope="col">Ingredient</th>
                  <th scope="col" className="num-cell">Quantity</th>
                  {comparable && <th scope="col">Share of batch</th>}
                  {hasCosting && <th scope="col" className="num-cell">Cost per KG</th>}
                  {hasCosting && <th scope="col" className="num-cell">Cost in Use</th>}
                  <th scope="col">Purpose</th>
                </tr>
              </thead>
              <tbody>
                {recipe.ingredients.map((ing, i) => {
                  const share = comparable && total ? (100 * amounts[i].value) / total : null;
                  const cost = costOf(ing, i);
                  return (
                    <tr key={i}>
                      <td>
                        <strong>{ing.name}</strong>
                        {unmetFor(ing.name).length > 0 && <span className="ing-unmet">{unmetFor(ing.name).map(unmetText).join(" · ")}</span>}
                      </td>
                      <td className="num-cell">{qtyText({ ...ing, unit: unitOf(ing) }) || "—"}</td>
                      {comparable && (
                        <td>
                          <span className="share">
                            <span className="share-track"><span style={{ width: `${Math.max(2, share)}%` }} /></span>
                            <span className="share-val">{+share.toFixed(1)}%</span>
                          </span>
                        </td>
                      )}
                      {hasCosting && <td className="num-cell">{money(live[i].cpk ?? cost?.cost_per_kg)}</td>}
                      {hasCosting && <td className="num-cell">{money(live[i].inUse != null ? round2(live[i].inUse) : comparable ? null : cost?.cost_in_use)}</td>}
                      <td className="muted">{ing.notes || "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
              {(comparable || hasCosting) && (
                <tfoot>
                  <tr>
                    <td><strong>Total</strong></td>
                    <td className="num-cell">
                      <strong>{totalQty || (comparable ? totalLabel : "")}</strong>
                      {totalQty && <span className="tot-cap">Total batch size</span>}
                    </td>
                    {comparable && <td><strong>100%</strong></td>}
                    {hasCosting && (
                      <td className="num-cell">
                        {(liveBatchCost ?? (comparable ? null : costing?.batch_cost)) != null && (
                          <>
                            <strong>{money(liveBatchCost ?? costing?.batch_cost)}</strong>
                            <span className="tot-cap">Total batch cost</span>
                          </>
                        )}
                      </td>
                    )}
                    {hasCosting && (
                      <td className="num-cell" title={allCosted ? `Recipe cost per ${costUnit}` : "Add a Cost per KG to every ingredient to see the recipe cost"}>
                        <strong>{money(liveCostPerKg ?? (comparable ? null : costing?.cost_per_kg))}</strong><span className="muted cost-unit"> /{costUnit}</span>
                        <span className="tot-cap">Recipe cost per {costUnit}</span>
                      </td>
                    )}
                    <td />
                  </tr>
                </tfoot>
              )}
            </table>
            {hasCosting && (
              <p className="cost-formulas">
                <span><strong>Cost in Use</strong> = Cost per KG × Quantity ÷ Total batch size</span>
                <span><strong>Total Batch Cost</strong> = Sum of (Quantity × Cost per KG)</span>
              </p>
            )}
          </div>
        ) : (
          <p className="recipe-empty">No ingredients yet.</p>
        )}
        {batchCheck(recipe).checked && !(editing.ingredients && batchLive) && (
          <p className={`batch-check ${batchCheck(recipe).ok ? "is-ok" : "is-over"}`} role={batchCheck(recipe).ok ? "status" : "alert"}>
            {batchCheck(recipe).message}
          </p>
        )}
      </section>

      {/* ---- production process ---- */}
      {/* Requirements points 1-3 and 6: costing, standards, process attachments; no Steps in new versions */}
      {readOnlyProp && !snapshot && <StandardsCard standards={extras?.standards} productId={product.id} readOnly onChanged={reloadExtras} />}
      {newVersion && (
        <CostComparison productId={product.id} recipe={recipe} fromVersion={extras?.latest_version}
          approve={approve} onApprove={setApprove} />
      )}
      {!newVersion && !snapshot && extras?.latest_cost_comparison && (
        <CostComparison productId={product.id} saved={extras.latest_cost_comparison} fromVersion={(extras?.latest_version || 1) - 1} />
      )}
      {/* One "Production process" box: type the steps, attach process files, or both (all optional).
          An earlier survey shows the process and files of the recipe it tested (view / download only). */}
      <AttachmentsCard productId={product.id} attachments={(snapshot ? snapshot.attachments : extras?.attachments) || []}
        readOnly={readOnly} onChanged={reloadExtras} title="Production process" icon="process" tone="rc-process"
        hint="Type the steps, attach process files (PDF, Word or JPG, up to 10 MB each), or both. Optional.">
        {readOnly ? (
          <p className={recipe.process ? "recipe-notes-text recipe-process-text" : "muted"}>{recipe.process || "No process written yet."}</p>
        ) : (
          <textarea className="input recipe-process" rows={6} value={recipe.process || ""} maxLength={10000}
            aria-label="Production process steps"
            placeholder={"e.g.\n1. Roast peanuts at 160 °C for 12 minutes.\n2. Mix besan, rice flour and spices into a batter.\n3. Coat the peanuts and fry at 180 °C for 4 minutes.\n4. Cool, then pack in nitrogen-flushed pouches."}
            onChange={(e) => setRecipe({ ...recipe, process: e.target.value })} />
        )}
      </AttachmentsCard>
      <LegacyStepsCard legacy={extras?.legacy_steps} />

      {/* ---- notes ---- */}
      <section className="recipe-card rc-tone rc-notes">
        <header className="recipe-card-head">
          <div>
            <h3><SectionIcon name="notes" />Notes</h3>
          </div>
        </header>
        {readOnly ? (
          <p className={recipe.notes ? "recipe-notes-text" : "muted"}>{recipe.notes || "No notes."}</p>
        ) : (
          <textarea className="input" rows={2} value={recipe.notes} placeholder="Optional"
            onChange={(e) => setRecipe({ ...recipe, notes: e.target.value })} />
        )}
      </section>

      {stdError && dirty && !readOnly && (
        <div className="round-blocked recipe-std-error" role="alert">
          <p><strong>{stdError.message}</strong></p>
          {/* Each unmet standard is shown beside its ingredient in the One Batch box; only rules
              about the whole recipe are listed here. */}
          {unmetWhole.length > 0 && (
            <ul className="recipe-std-fails">
              {unmetWhole.map((f) => <li key={f.rule_id}>{unmetText(f)}</li>)}
            </ul>
          )}
        </div>
      )}

      {dirty && !readOnly && (
        <div className="recipe-savebar" role="status">
          <span>{missing.length ? `Add ${missing.join(", ").replace(/, ([^,]*)$/, " and $1")} to save the recipe.`
            : !batchCheck(recipe).ok ? "Fix the batch weight to save: the ingredients must weigh at least the batch, and no more than its tolerance."
            : stdError ? "Not saved: change the ingredients marked in the One Batch box so the recipe meets its standards, then save again."
            : "You have unsaved changes to the recipe."}</span>
          <span className="recipe-savebar-actions">
            <button type="button" className="btn btn-secondary btn-sm" onClick={discard} disabled={busy}>Discard</button>
            <button type="button" className="btn btn-primary btn-sm" data-enter-default onClick={save} disabled={busy || !batchCheck(recipe).ok || missing.length > 0}>
              {busy ? "Saving…" : "Save recipe"}
            </button>
          </span>
        </div>
      )}

      {!snapshot && <RecipeHistory key={historyKey} productId={product.id} canDelete={!readOnly}
        onDeleted={(text) => {
          setReloadKey((k) => k + 1);
          setHistoryKey((k) => k + 1);
          onNotice({ tone: "ok", text });
          onSaved?.();
        }}
        onError={(text) => onNotice({ tone: "error", text })} />}
    </div>
  );
}
/* ================================================================
   Recipe version history (Catalog -> product -> Recipe, and the organization portal)
   Every save is a version: who saved it, when, and what changed. Any two
   versions can be compared side by side.
   ================================================================ */

const ROLE_NAMES = { admin: "Admin", client: "Super Admin", executive: "Survey person" };
const keyOf = (text) => String(text || "").trim().toLowerCase();
const qty = (i) => [i?.quantity, i?.unit].filter((x) => String(x || "").trim()).join(" ") || "—";

function compareRecipes(a, b) {
  const ra = a?.recipe || {};
  const rb = b?.recipe || {};
  const names = [];
  [...(ra.ingredients || []), ...(rb.ingredients || [])].forEach((i) => {
    if (i?.name && !names.some((n) => keyOf(n) === keyOf(i.name))) names.push(i.name);
  });
  const find = (list, name) => (list || []).find((i) => keyOf(i.name) === keyOf(name));
  const ingredients = names.map((name) => {
    const x = find(ra.ingredients, name);
    const y = find(rb.ingredients, name);
    return { name, a: x ? qty(x) : null, b: y ? qty(y) : null, changed: (x ? qty(x) : null) !== (y ? qty(y) : null) };
  });
  const stepText = (s) => [s.title, s.temperature, s.duration].filter(Boolean).join(" · ");
  const rows = Math.max((ra.steps || []).length, (rb.steps || []).length);
  const steps = Array.from({ length: rows }, (_, k) => {
    const x = ra.steps?.[k];
    const y = rb.steps?.[k];
    return { n: k + 1, a: x ? stepText(x) : null, b: y ? stepText(y) : null, changed: (x ? stepText(x) : null) !== (y ? stepText(y) : null) };
  });
  return { ingredients, steps, batch: { a: batchLabel(ra) || "—", b: batchLabel(rb) || "—" } };
}

function RecipeHistory({ productId, canDelete = false, onDeleted, onError }) {
  const [state, setState] = useState({ loading: true, error: "", versions: [] });
  const [open, setOpen] = useState(false);
  const [pair, setPair] = useState(null); // [older, newer] version numbers being compared

  useEffect(() => {
    let alive = true;
    getRecipeVersions(productId)
      .then((d) => alive && setState({ loading: false, error: "", versions: d?.versions || [] }))
      .catch(() => alive && setState({ loading: false, error: "The version history couldn't be loaded.", versions: [] }));
    return () => {
      alive = false;
    };
  }, [productId]);

  const { versions } = state;
  if (state.loading || (!versions.length && !state.error)) return null;
  const byNumber = (n) => versions.find((v) => v.version === n);
  const startCompare = (v) => {
    const previous = versions.find((x) => x.version < v.version);
    setPair([previous ? previous.version : v.version, v.version]);
  };
  const cmp = pair ? compareRecipes(byNumber(pair[0]), byNumber(pair[1])) : null;
  // A version saved by mistake: the latest one, while no survey uses it.
  const removeVersion = async (v) => {
    const previous = versions.find((x) => x.version < v.version);
    const ok = await confirmDialog({
      title: `Delete recipe version ${v.version}?`,
      message: previous
        ? `No survey uses version ${v.version}. The recipe goes back to version ${previous.version}, and the next change becomes version ${v.version} again.`
        : `No survey uses version ${v.version}, the only version. The product will have no recipe until you add one.`,
      confirmLabel: `Delete v${v.version}`,
      cancelLabel: "Keep it",
      danger: true,
    });
    if (!ok) return;
    try {
      await deleteRecipeVersion(productId, v.version);
      onDeleted?.(previous ? `Version ${v.version} was deleted. The recipe is back to version ${previous.version}.` : `Version ${v.version} was deleted.`);
    } catch (err) {
      onError?.(catalogError(err, "The version couldn't be deleted."));
    }
  };

  return (
    <section className="recipe-history rc-tone rc-history" aria-labelledby={`history-${productId}`}>
      <div className="recipe-history-head">
        <div>
          <h3 id={`history-${productId}`}><SectionIcon name="history" />Version history</h3>
          <p className="muted">
            {versions.length} {versions.length === 1 ? "version" : "versions"} · latest v{versions[0].version} by{" "}
            {versions[0].changed_by_name || "—"} {versions[0].changed_at ? `· ${ago(versions[0].changed_at)}` : ""}
          </p>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? "Hide history" : "Show history"}
        </button>
      </div>
      {state.error && <p className="form-error" role="alert">{state.error}</p>}

      {open && (
        <>
          <ol className="version-list">
            {versions.map((v) => (
              <li key={v.version} className={`version-item${v.changed_by_role === "client" ? " is-client" : ""}`}>
                <div className="version-meta">
                  <span className="version-no">v{v.version}</span>
                  <span>
                    <strong>{v.changed_by_name || "Earlier recipe"}</strong>
                    {v.changed_by_role && <span className={`status-chip ${v.changed_by_role === "client" ? "is-act" : "is-neutral"}`}>{ROLE_NAMES[v.changed_by_role] || v.changed_by_role}</span>}
                    <span className="muted"> · {when(v.changed_at)}</span>
                  </span>
                  {v.version !== versions[versions.length - 1].version && (
                    <button type="button" className="link-btn" onClick={() => startCompare(v)}>Compare with previous</button>
                  )}
                  {canDelete && v.version === versions[0].version && !v.rounds?.length && (
                    <button type="button" className="link-btn danger" onClick={() => removeVersion(v)}
                      title="Saved by mistake? The latest version can be deleted while no survey uses it.">Delete this version</button>
                  )}
                </div>
                {v.changes?.length > 0 && (
                  <ul className="version-changes">
                    {v.changes.map((c) => <li key={c}>{c}</li>)}
                  </ul>
                )}
                {(v.rounds?.length > 0 || v.project) && (
                  <div className="version-rounds">
                    {v.project && (
                      <span className="version-project" title={`Project of version ${v.version}: ${v.project.project_name}`}>
                        {v.project.project_code}
                      </span>
                    )}
                    {v.rounds?.length > 0 && <span className="muted">Tested in</span>}
                    {v.rounds.map((r) => (
                      <span key={r.number} className={`round-chip${r.status === "live" ? " is-live" : ""}`}>Survey {r.number}</span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ol>

          {cmp && (
            <div className="version-compare" role="region" aria-label="Compare recipe versions">
              <div className="version-compare-head">
                <strong>Compare</strong>
                <Select className="select select-sm" value={pair[0]} onChange={(e) => setPair([Number(e.target.value), pair[1]])} aria-label="Older version">
                  {versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}
                </Select>
                <span aria-hidden="true">→</span>
                <Select className="select select-sm" value={pair[1]} onChange={(e) => setPair([pair[0], Number(e.target.value)])} aria-label="Newer version">
                  {versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}
                </Select>
                <button type="button" className="link-btn" onClick={() => setPair(null)}>Close</button>
              </div>
              <div className="table-wrap">
                <table className="data-table version-table">
                  <thead>
                    <tr><th scope="col">Ingredient</th><th scope="col">v{pair[0]}</th><th scope="col">v{pair[1]}</th></tr>
                  </thead>
                  <tbody>
                    <tr className={cmp.batch.a !== cmp.batch.b ? "is-changed" : ""}>
                      <td><em>Batch size</em></td><td>{cmp.batch.a}</td><td>{cmp.batch.b}</td>
                    </tr>
                    {cmp.ingredients.map((r) => (
                      <tr key={r.name} className={r.changed ? "is-changed" : ""}>
                        <td>{r.name}</td>
                        <td>{r.a ?? <span className="muted">not used</span>}</td>
                        <td>{r.b ?? <span className="muted">removed</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="table-wrap">
                <table className="data-table version-table">
                  <thead>
                    <tr><th scope="col">Step</th><th scope="col">v{pair[0]}</th><th scope="col">v{pair[1]}</th></tr>
                  </thead>
                  <tbody>
                    {cmp.steps.map((r) => (
                      <tr key={r.n} className={r.changed ? "is-changed" : ""}>
                        <td>{r.n}</td>
                        <td>{r.a ?? <span className="muted">—</span>}</td>
                        <td>{r.b ?? <span className="muted">—</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/* ================================================================
   Rounds (Catalog -> product): read-only for admins. The organization starts
   rounds in its portal; surveys from the field app join the live round by
   themselves. A live round can be ended early (e.g. the field work stopped).
   ================================================================ */

const shortDate = (iso) => {
  const d = iso ? new Date(iso) : null;
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
};

function RoundsTab({ product, notify, onChanged, onOpenRound }) {
  const [state, setState] = useState({ loading: true, error: "", rounds: [] });
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      const d = await getProductRounds(product.id);
      setState({ loading: false, error: "", rounds: d?.rounds || [] });
    } catch (err) {
      setState({ loading: false, error: catalogError(err, "The surveys couldn't be loaded."), rounds: [] });
    }
  }, [product.id]);
  useEffect(() => {
    load();
  }, [load]);

  const end = async (r) => {
    const ok = await confirmDialog({
      title: `End Survey ${r.number} now?`,
      message: `${r.done} of ${r.target} consumers have been surveyed. New responses for ${product.name} will still be filed under this survey until the Super Admin starts the next one.`,
      confirmLabel: `End Survey ${r.number}`,
      cancelLabel: "Keep collecting",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await endProductRound(product.id, r.number);
      notify("ok", `Survey ${r.number} of ${product.name} has ended.`);
      await load();
      onChanged?.();
    } catch (err) {
      notify("error", catalogError(err, "The survey couldn't be ended."));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (r) => {
    const ok = await confirmDialog({
      title: `Delete Survey ${r.number}?`,
      message: `Survey ${r.number} of ${product.name} has no responses yet. It is removed with its action plans and team assignments; the recipe versions stay.`,
      confirmLabel: `Delete Survey ${r.number}`,
      cancelLabel: "Keep it",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteProductRound(product.id, r.number);
      notify("ok", `Survey ${r.number} of ${product.name} was deleted.`);
      await load();
      onChanged?.();
    } catch (err) {
      notify("error", catalogError(err, "The survey couldn't be deleted."));
    } finally {
      setBusy(false);
    }
  };

  if (state.loading) return <p className="muted">Loading surveys…</p>;
  if (state.error) return <p className="form-error" role="alert">{state.error}</p>;
  const rounds = [...state.rounds].reverse();
  return (
    <div className="rounds-tab">
      <header className="tab-head">
        <div>
          <h3>Surveys</h3>
          <p className="muted">
            Surveys are started by the organization in its portal. Responses from the field app go into the live survey automatically.
          </p>
        </div>
      </header>
      {rounds.length === 0 ? (
        <p className="muted">No surveys yet. The first response for {product.name} opens Survey 1.</p>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Survey</th>
                <th scope="col">Status</th>
                <th scope="col">Recipe</th>
                <th scope="col">Progress</th>
                <th scope="col">Started by</th>
                <th scope="col">Rating</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rounds.map((r) => (
                <tr key={r.number}>
                  <td><strong>Survey {r.number}</strong><div className="muted small">{shortDate(r.started_at)}{r.closed_at ? ` – ${shortDate(r.closed_at)}` : " – now"}</div></td>
                  <td>
                    <span className={`round-chip${r.status === "live" ? " is-live" : ""}`}>
                      {r.status === "live" ? "Collecting" : r.closed_reason === "ended" ? "Ended early" : "Completed"}
                    </span>
                  </td>
                  <td>{r.recipe_version ? `v${r.recipe_version}` : "—"}</td>
                  <td>
                    <div className="cell-progress">
                      <div className="mini-progress" aria-hidden="true">
                        <span style={{ width: `${Math.min(100, (r.done / Math.max(1, r.target)) * 100)}%` }} />
                      </div>
                      <span className="cell-progress-text">{r.done} of {r.target}</span>
                    </div>
                  </td>
                  <td>
                    {r.started_by_name}
                    {r.started_by_role === "client" && <span className="status-chip is-act">Super Admin</span>}
                    {r.note && <div className="muted small">“{r.note}”</div>}
                    {r.due_date && <div className="muted small">Wanted by {shortDate(r.due_date)}</div>}
                  </td>
                  <td>{r.rating != null ? `${r.rating.toFixed(1)} ★` : "—"}</td>
                  <td className="cell-actions">
                    {onOpenRound && (
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenRound(product.id, r.number)}>Open report</button>
                    )}
                    {r.status === "live" && (
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => end(r)} disabled={busy}>End survey</button>
                    )}
                    {r.number === state.rounds[state.rounds.length - 1]?.number && !r.done && (
                      <button type="button" className="btn btn-secondary btn-sm acct-danger" onClick={() => remove(r)} disabled={busy}
                        title="Started by mistake? A survey can be deleted while it has no responses.">Delete</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}