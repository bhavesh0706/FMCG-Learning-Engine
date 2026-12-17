import { useEffect, useState } from "react";
import { addStandard, changeStandard, errorText } from "../services/nextApi";
import { getCategories } from "../services/feedbackApi";
import Select from "./Select";
import ComboInput from "./ComboInput";
import { fillMap, lovReady, lovValues, masterOptions, onLovLoaded } from "../services/lov";
import { unitCode, unitGroups } from "../services/units";
import { money as formatMoney, currencySymbol } from "../services/currency";

/*
  One recipe standard rule: add or edit (services/recipe_tools.py checks it).
  Scope, exactly one:
    productId given  -> this product only (product page)
    otherwise        -> chosen explicitly: all products, or one category (Recipe Master)
  There is no default "everything": a rule applies only where it was meant to.
*/
export const KINDS = {
  required_ingredient: "Must contain an ingredient",
  ingredient_share: "Ingredient Usage % of the Batch",
  ingredient_cost_per_kg: "Ingredient cost at most (per UOM)",
  max_cost_per_kg: "Recipe cost at most (per UOM, whole recipe)",
  costs_complete: "Every ingredient has a Cost per KG",
  custom: "Custom rule (by quantity)",
};
// The starting labels, kept for rules whose type was later deleted in Master (still shown by name).
const KIND_DEFAULTS = { ...KINDS };
// Labels from Master > Recipe standard type once the lists load (the values above are the fallback).
// Every active rule type in Master (built-in and added, each added one checked like a built-in rule).
const KIND_BASE = {};
const baseKind = (code) => KIND_BASE[code] || code;
// Limits take plain positive numbers only: digits and one decimal point (20.5), no minus sign or letters.
const numOnly = (v) => String(v).replace(/[^0-9.]/g, "").replace(/(\..*)\./g, "$1");
onLovLoaded(() => {
  fillMap(KINDS, "RECIPE_STANDARD_TYPE");
  Object.keys(KIND_BASE).forEach((k) => delete KIND_BASE[k]);
  (lovValues("RECIPE_STANDARD_TYPE") || []).forEach((v) => { if (v.extra?.behaves_like) KIND_BASE[v.code] = v.extra.behaves_like; });
});
/** The label of a rule's type: its Master type if chosen there, else the built-in one. */
export const kindLabel = (r) => KINDS[r.type_code] || KINDS[r.kind] || KIND_DEFAULTS[r.kind] || r.type_code || r.kind;
const NEEDS_INGREDIENT = ["required_ingredient", "ingredient_share", "ingredient_cost_per_kg", "custom"];
// Rules whose limits have a unit of measure (quantity, or a price per unit).
const HAS_UOM = ["custom", "ingredient_cost_per_kg", "max_cost_per_kg"];
const asText = (v) => (v == null ? "" : String(v));

export function ruleCondition(rule) {
  const r = { ...rule, kind: baseKind(rule.kind) };
  const money = (v) => formatMoney(v);
  const u = r.unit || "kg";
  if (r.kind === "required_ingredient") return `contains ${r.ingredient}`;
  if (r.kind === "ingredient_share") {
    const lo = r.min_value, hi = r.max_value;
    return `${r.ingredient}: ${lo != null && hi != null ? (Number(lo) === Number(hi) ? `${lo}% of the batch` : `${lo}% – ${hi}%`) : lo != null ? `at least ${lo}%` : `at most ${hi}%`}`;
  }
  if (r.kind === "ingredient_cost_per_kg") return `${r.ingredient} at most ${money(r.max_value)}/${u}`;
  if (r.kind === "max_cost_per_kg") return `recipe at most ${money(r.max_value)}/${u}`;
  if (r.kind === "manual") return "written rule, checked manually";
  if (r.kind === "custom") {
    if (!r.ingredient) return "written rule, checked manually";
    const lo = r.min_value, hi = r.max_value;
    return `${r.ingredient}: ${lo != null && hi != null ? `${lo} – ${hi} ${u}` : lo != null ? `at least ${lo} ${u}` : `at most ${hi} ${u}`}`;
  }
  return "every ingredient costed";
}

function suggestName(kind, ingredient) {
  const i = String(ingredient || "").trim();
  if (!i) return "";
  const b = baseKind(kind);
  return b === "required_ingredient" ? `Contains ${i}` : b === "ingredient_share" ? `${i} usage %`
    : b === "ingredient_cost_per_kg" ? `${i} cost limit` : b === "custom" ? `${i} quantity` : i;
}

/** The rule type a new rule starts with: the one asked for, else "Ingredient Usage % of the Batch". */
const defaultKind = (initialKind) => {
  if (initialKind) return initialKind;
  const codes = (lovValues("RECIPE_STANDARD_TYPE") || []).map((v) => v.code).filter((c) => baseKind(c) !== "custom");
  return codes.includes("ingredient_share") || !codes.length ? "ingredient_share" : codes[0];
};

/**
 * The form's values. A saved rule (editing) loads exactly its own values; a new rule (rule = null)
 * always starts from the defaults of its type, never from another rule or an earlier form.
 */
export function initialRuleForm(rule = null, initialKind = null) {
  if (!rule) {
    return { name: "", kind: defaultKind(initialKind), ingredient: "", min_value: "", max_value: "", unit: "kg", scope: "" };
  }
  // Usage %: one box. A rule saved earlier as a range (63% – 68%) opens at its middle (65.5%).
  const share = baseKind(rule.kind) === "ingredient_share";
  const lo = rule.min_value, hi = rule.max_value;
  const sharePct = lo != null && hi != null ? +((Number(lo) + Number(hi)) / 2).toFixed(4) : lo ?? hi;
  return {
    name: rule.name || "",
    kind: (rule.type_code && KINDS[rule.type_code] ? rule.type_code : rule.kind) || defaultKind(initialKind),
    ingredient: rule.ingredient || "",
    min_value: share ? asText(sharePct) : asText(rule.min_value), max_value: share ? asText(sharePct) : asText(rule.max_value), unit: unitCode(rule.unit) || "kg",
    scope: rule.applies_to_all ? "all" : rule.category_id ? String(rule.category_id) : "",
  };
}

/**
 * The form after choosing another rule type: values that mean something else in the new type are
 * cleared and its defaults set. Min / max (a % in one type, a price or a quantity in another) and the UOM
 * always start again; the ingredient stays only when the new type also needs one; a name the form
 * suggested follows the new type (a name the person typed is kept). The scope is not type-specific.
 */
export function switchRuleKind(form, kind) {
  if (!kind || kind === form.kind) return form;
  const keepIngredient = NEEDS_INGREDIENT.includes(baseKind(form.kind)) && NEEDS_INGREDIENT.includes(baseKind(kind));
  const ingredient = keepIngredient ? form.ingredient : "";
  const suggested = !form.name.trim() || form.name === suggestName(form.kind, form.ingredient);
  return {
    ...form, kind, ingredient, min_value: "", max_value: "", unit: "kg",
    name: suggested ? suggestName(kind, ingredient) : form.name,
  };
}

const sameForm = (a, b) => Object.keys(a).every((k) => a[k] === b[k]);
const norm = (t) => String(t || "").trim().toLowerCase().replace(/\s+/g, " ");
// The rule type a saved rule is checked as (its Master type when it has one).
const ruleKind = (r) => baseKind((r.type_code && KINDS[r.type_code] ? r.type_code : r.kind) || "");

/**
 * What the Recipe Standards tab still needs before the recipe can be written: every approved
 * ingredient needs its three rules (must contain, usage % of the batch, cost at most) and the
 * product needs one overall recipe-cost rule. Only active rules count.
 * Returns a list of { ingredient, kind, label } (ingredient null = the overall cost rule).
 */
export const PER_INGREDIENT_KINDS = ["required_ingredient", "ingredient_share", "ingredient_cost_per_kg"];
export function standardsMissing(approved = [], rules = []) {
  const key = (n) => String(n || "").trim().toLowerCase();
  const have = new Set(rules.filter((r) => r.is_active !== false).map((r) => `${ruleKind(r)}|${key(r.ingredient)}`));
  const missing = [];
  if (!approved.length) missing.push({ ingredient: null, kind: "approved", label: "Add the approved ingredients" });
  approved.forEach((n) => PER_INGREDIENT_KINDS.forEach((k) => {
    if (!have.has(`${k}|${key(n)}`)) missing.push({ ingredient: n, kind: k, label: KINDS[k] || KIND_DEFAULTS[k] || k });
  }));
  // The ingredients' Usage % must add up to exactly 100% of the batch: not less, not more.
  const shares = rules.filter((r) => r.is_active !== false && ruleKind(r) === "ingredient_share");
  if (shares.length) {
    const total = Math.round(shares.reduce((s, r) => s + Number(r.max_value ?? r.min_value ?? 0), 0) * 100) / 100;
    if (total !== 100) {
      missing.push({ ingredient: null, kind: "share_total",
        label: `Usage % adds up to ${total}%: it must total exactly 100% (${total < 100 ? `${Math.round((100 - total) * 100) / 100}% still to give` : `${Math.round((total - 100) * 100) / 100}% too much`})` });
    }
  }
  if (![...have].some((h) => h.startsWith("max_cost_per_kg|"))) {
    missing.push({ ingredient: null, kind: "max_cost_per_kg", label: KINDS.max_cost_per_kg || KIND_DEFAULTS.max_cost_per_kg || "Recipe cost at most" });
  }
  return missing;
}

/**
 * Ingredients that already have a rule of this same type (other than the rule being edited): one
 * "Must contain sugar" is enough, so sugar isn't offered again for that type. Another type
 * (e.g. "sugar usage %") still offers it.
 */
export function ingredientsTaken(rules = [], kind, editingId = null) {
  const b = baseKind(kind);
  if (!NEEDS_INGREDIENT.includes(b)) return new Set();
  return new Set((rules || []).filter((r) => r.id !== editingId && r.ingredient && ruleKind(r) === b).map((r) => norm(r.ingredient)));
}

export default function StandardRuleForm({ productId = null, rule = null, onSaved, onCancel, initialKind = null, approved = [], rules = [], onDirtyChange }) {
  const [f, setF] = useState(() => initialRuleForm(rule, initialKind));
  const [start, setStart] = useState(() => initialRuleForm(rule, initialKind)); // what "unchanged" means
  // Reused for another rule (or switched between adding and editing): start again from that rule, so
  // nothing typed for one rule can stay in the form of another.
  const [forRule, setForRule] = useState(rule?.id ?? null);
  if ((rule?.id ?? null) !== forRule) {
    const fresh = initialRuleForm(rule, initialKind);
    setForRule(rule?.id ?? null);
    setF(fresh);
    setStart(fresh);
  }
  const dirty = !sameForm(f, start);
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const [categories, setCategories] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (productId) return;
    getCategories().then((r) => setCategories(Array.isArray(r) ? r : r?.categories || [])).catch(() => {});
  }, [productId]);
  const bk = baseKind(f.kind); // the built-in rule the chosen type is checked like
  // The product's other rules of this same type: their ingredients aren't offered again.
  const taken = ingredientsTaken(rules, f.kind, rule?.id ?? null);
  const options = approved.filter((a) => !taken.has(norm(a)));
  const num = (v) => (String(v).trim() === "" ? null : Number(String(v).replace(/,/g, "")));
  const save = async () => {
    if (busy) return;
    setError("");
    if (!productId && !f.scope) return setError("Choose what the rule applies to.");
    if (bk === "ingredient_share") {
      const pct = num(f.max_value);
      if (pct == null || !(pct > 0) || pct > 100) return setError("Enter the ingredient's Usage % of the batch (more than 0, at most 100).");
      // The product's Usage % rules together can't go above 100% of the batch (the server checks it too).
      if (productId) {
        const used = (rules || []).filter((r) => r.id !== (rule?.id ?? null) && ruleKind(r) === "ingredient_share" && r.is_active !== false)
          .reduce((n, r) => n + Number(r.max_value ?? r.min_value ?? 0), 0);
        if (used + pct > 100 + 1e-9) {
          return setError(`Usage % of this product's ingredients would total ${+(used + pct).toFixed(2)}%: it can't go above 100%. `
            + `${+used.toFixed(2)}% is already used by its other rules, so at most ${+Math.max(0, 100 - used).toFixed(2)}% is left for this ingredient.`);
        }
      }
    }
    if (NEEDS_INGREDIENT.includes(bk) && taken.has(norm(f.ingredient))) {
      return setError(`“${f.ingredient.trim()}” already has a “${KINDS[f.kind] || f.kind}” rule: edit that rule instead.`);
    }
    const body = {
      name: f.name.trim(), kind: f.kind, ingredient: NEEDS_INGREDIENT.includes(bk) ? f.ingredient.trim() || null : null,
      // Usage %: one exact share of the batch (R&D), saved as min = max.
      min_value: bk === "ingredient_share" ? num(f.max_value) : bk === "custom" ? num(f.min_value) : null,
      max_value: ["ingredient_share", "ingredient_cost_per_kg", "max_cost_per_kg", "custom"].includes(bk) ? num(f.max_value) : null,
      unit: HAS_UOM.includes(bk) ? f.unit : null,
      product_id: productId || null,
      category_id: !productId && f.scope && f.scope !== "all" ? Number(f.scope) : null,
      applies_to_all: !productId && f.scope === "all",
    };
    setBusy(true);
    try {
      const saved = rule ? await changeStandard(rule.id, body) : await addStandard(body);
      if (!rule) {
        // A new rule is saved: the form starts again completely (type, unit and all), never half-filled.
        const fresh = initialRuleForm(null, initialKind);
        setF(fresh);
        setStart(fresh);
      }
      onSaved?.(saved);
    } catch (err) {
      setError(errorText(err, "The rule couldn't be saved."));
    } finally {
      setBusy(false);
    }
  };
  const isCost = bk === "ingredient_cost_per_kg" || bk === "max_cost_per_kg";
  const units = unitGroups();
  const uomSelect = (
    <Select className="input std-uom" value={f.unit} aria-label="UOM (unit of measure)" title="UOM (unit of measure)"
      onChange={(e) => setF({ ...f, unit: e.target.value })}>
      {units.flatMap(([cat, us]) => us.map(([code, label]) => (
        <option key={`${cat}-${code}`} value={code} title={cat}>{isCost ? `per ${code}` : code} · {label}</option>
      )))}
    </Select>
  );
  return (
    <div className="std-form" data-enter-scope>
      <Select className="input" value={f.kind} aria-label="Rule type" onChange={(e) => {
        const kind = e.target.value;
        setError("");
        setF((cur) => {
          const next = switchRuleKind(cur, kind);
          // The ingredient kept from the other type already has a rule of this type: choose another.
          return ingredientsTaken(rules, kind, rule?.id ?? null).has(norm(next.ingredient)) ? { ...next, ingredient: "", name: next.name === suggestName(kind, next.ingredient) ? "" : next.name } : next;
        });
      }}>
        {/* Only the types in Master > Recipe standard type (nothing written in the code). */}
        {masterOptions("RECIPE_STANDARD_TYPE")
          .filter((v) => baseKind(v.code) !== "custom" || v.code === f.kind)
          .map((v) => <option key={v.code} value={v.code}>{v.label}</option>)}
        {/* A rule being edited keeps its type even if that type was deleted from Master. */}
        {!masterOptions("RECIPE_STANDARD_TYPE").some((v) => v.code === f.kind) && (rule || !lovReady()) && (
          <option value={f.kind}>{KINDS[f.kind] || KIND_DEFAULTS[f.kind] || f.kind}</option>
        )}
      </Select>
      {/* Rule type, then the ingredient (the approved ingredients are suggested; typing works too), then its name. */}
      {NEEDS_INGREDIENT.includes(bk) && (
        <>
          <ComboInput className="input" options={options}
            placeholder={approved.length && !options.length ? "Every approved ingredient has this rule" : approved.length ? "Choose or type an ingredient" : "Ingredient, e.g. cardamom powder"}
            value={f.ingredient} aria-label="Ingredient"
            onChange={(ingredient) => {
              // Suggest a name from the type and ingredient until one is typed.
              const auto = !f.name.trim() || f.name === suggestName(f.kind, f.ingredient);
              setError("");
              setF({ ...f, ingredient, name: auto ? suggestName(f.kind, ingredient) : f.name });
            }} />
        </>
      )}
      <input className="input" placeholder={bk === "custom" ? "Rule name, e.g. Paneer quantity" : `Rule name, e.g. Cardamom at most ${currencySymbol()}2,500/kg`} value={f.name} aria-label="Rule name"
        onChange={(e) => setF({ ...f, name: e.target.value })} />
      {bk === "custom" && (
        <>
          <input className="input" inputMode="decimal" placeholder={`Min ${f.unit}`} value={f.min_value} aria-label={`Min quantity in ${f.unit}`}
            onChange={(e) => setF({ ...f, min_value: numOnly(e.target.value) })} />
          <input className="input" inputMode="decimal" placeholder={`Max ${f.unit}`} value={f.max_value} aria-label={`Max quantity in ${f.unit}`}
            onChange={(e) => setF({ ...f, max_value: numOnly(e.target.value) })} />
          {uomSelect}
        </>
      )}
      {(bk === "ingredient_share" || isCost) && (
        <input className="input" inputMode="decimal" placeholder={isCost ? `Max ${currencySymbol()} per ${f.unit}` : "Usage % of the batch, e.g. 65"} value={f.max_value}
          aria-label={isCost ? `Max ${currencySymbol()} per ${f.unit}` : "Usage %"} onChange={(e) => setF({ ...f, max_value: numOnly(e.target.value) })} />
      )}
      {isCost && uomSelect}
      {!productId && (
        <Select className="input" value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })} aria-label="Applies to">
          <option value="">Applies to…</option>
          <option value="all">All products</option>
          {categories.map((c) => <option key={c.id} value={c.id}>Only {c.name}</option>)}
        </Select>
      )}
      <button type="button" className="btn btn-primary btn-sm" disabled={busy || f.name.trim().length < 3} onClick={save}>
        {busy ? "Saving…" : rule ? "Save rule" : productId ? "Add product rule" : "Add rule"}
      </button>
      {onCancel && <button type="button" className="btn btn-secondary btn-sm" onClick={onCancel}>Cancel</button>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  );
}