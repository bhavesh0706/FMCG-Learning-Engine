import { lovValues } from "./lov";

/*
  The currency every price is shown in: the ACTIVE value of Master > Currency
  (backend services/currency.py). It starts as GHS (Ghanaian cedi). Prices are stored as
  plain numbers, so switching the currency changes their label, not their value.
*/
const DEFAULT = { code: "GHS", symbol: "GH₵", name: "Ghanaian Cedi" };
const SYMBOLS = { GHS: "GH₵", INR: "₹" };

/** { code, symbol, name } of the applicable currency (GHS until the lists load). */
export function currency() {
  const v = lovValues("CURRENCY")?.find((x) => x.is_active !== false);
  if (!v) return DEFAULT;
  const code = String(v.code || "").trim().toUpperCase() || DEFAULT.code;
  return { code, symbol: v.extra?.symbol || SYMBOLS[code] || code, name: v.label };
}

/** The symbol for labels, e.g. "Cost per KG (GH₵)". */
export const currencySymbol = () => currency().symbol;

/** A price on screen: GH₵1,234.5 (up to 2 decimals); "—" when unknown. */
export function money(v, dash = "—") {
  if (v == null || v === "") return dash;
  const { code, symbol } = currency();
  return `${symbol}${Number(v).toLocaleString(code === "INR" ? "en-IN" : undefined, { maximumFractionDigits: 2 })}`;
}

/** A price in a PDF (its fonts may lack ₵): GHS 1,234.5; "-" when unknown. */
export function moneyText(v, dash = "-") {
  if (v == null || v === "") return dash;
  const { code } = currency();
  return `${code} ${Number(v).toLocaleString(code === "INR" ? "en-IN" : undefined, { maximumFractionDigits: 2 })}`;
}
