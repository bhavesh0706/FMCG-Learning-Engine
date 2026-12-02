import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReportPrompt from "./ReportPrompt";
import { errorText, getReportOptions } from "../services/nextApi";
import { onDataChanged } from "../services/auth";

// Live data: reloaded every REFRESH_MS while the page is visible, when the tab comes back into view,
// and after any change saved in this browser, so new responses and analyses show without a reload.
const REFRESH_MS = 20000;

/* Analytics: a PowerPoint from a prompt across one, several or all products.
   Laid out as three steps: choose products, describe the deck, download it. */
const STEPS = [
  ["Choose products", "One, several or all of them"],
  ["Describe the deck", "Or pick a ready-made request"],
  ["Download", "A PowerPoint built from the surveys"],
];

export default function AnalyticsPage() {
  const [opts, setOpts] = useState(null);
  const [error, setError] = useState("");
  const [picked, setPicked] = useState([]);
  const [q, setQ] = useState("");
  const [updatedAt, setUpdatedAt] = useState(null);
  const busy = useRef(false);
  const load = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const next = await getReportOptions();
      setOpts(next);
      setError("");
      setUpdatedAt(new Date());
      // A product that can no longer be reported on (no valid response) is unselected.
      const ok = new Set((next.products || []).filter((p) => p.reportable).map((p) => p.id));
      setPicked((x) => x.filter((id) => ok.has(id)));
    } catch (err) {
      setError(errorText(err, "Products couldn't be loaded."));
    } finally {
      busy.current = false;
    }
  }, []);
  useEffect(() => {
    load();
    const tick = () => { if (document.visibilityState === "visible") load(); };
    const timer = setInterval(tick, REFRESH_MS);
    document.addEventListener("visibilitychange", tick);
    window.addEventListener("focus", tick);
    const stop = onDataChanged(tick, 400);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
      window.removeEventListener("focus", tick);
      stop();
    };
  }, [load]);
  const products = useMemo(() => opts?.products || [], [opts]);
  // Changes whenever responses or analyses change: a prepared PowerPoint then says it's out of date.
  const dataVersion = products.map((p) => `${p.id}:${p.responses}:${p.analyzed}`).join("|");
  const groups = useMemo(() => {
    const out = {};
    const needle = q.trim().toLowerCase();
    products.filter((p) => !needle || `${p.name} ${p.category}`.toLowerCase().includes(needle))
      .forEach((p) => (out[p.category || "Other"] ||= []).push(p));
    return out;
  }, [products, q]);
  // Only products with at least one consumer response can get a PowerPoint.
  const all = products.filter((p) => p.reportable).map((p) => p.id);
  const responses = products.reduce((n, p) => n + (p.responses || 0), 0);
  const analyzed = products.reduce((n, p) => n + (p.analyzed || 0), 0);
  const toggle = (id) => setPicked((x) => (x.includes(id) ? x.filter((i) => i !== id) : [...x, id]));
  const toggleGroup = (ids) => setPicked((x) => (ids.length && ids.every((id) => x.includes(id)) ? x.filter((i) => !ids.includes(i)) : [...new Set([...x, ...ids])]));
  const chosen = products.filter((p) => picked.includes(p.id));
  const step = picked.length ? 2 : 1;

  return (
    <section className="pc an-page" aria-labelledby="analytics-title">
      <div className="home-head">
        <div className="page-heading">
          <h1 id="analytics-title">Analytics</h1>
          <p className="home-sub">PowerPoint reports from a prompt, for one, several or all products. Every number comes from the surveys.</p>
        </div>
      </div>

      <div className="an-hero">
        <div className="an-hero-text">
          <span className="an-hero-eyebrow">Report builder</span>
          <strong>Turn your consumer surveys into a ready-to-present deck</strong>
          <span>{products.length} products · {responses} consumer {responses === 1 ? "response" : "responses"} ({analyzed} analyzed)</span>
          {updatedAt && <span className="an-live" title="Refreshes by itself every 20 seconds"><span className="an-live-dot" aria-hidden="true" />Live · updated {updatedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>}
        </div>
        <ol className="an-steps" aria-label="How it works">
          {STEPS.map(([title, note], i) => (
            <li key={title} className={i + 1 < step ? "is-done" : i + 1 === step ? "is-current" : ""}>
              <span className="an-step-num" aria-hidden="true">{i + 1 < step ? "✓" : i + 1}</span>
              <span><strong>{title}</strong><span>{note}</span></span>
            </li>
          ))}
        </ol>
      </div>

      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="analytics-grid an-grid">
        <section className="panel an-products" aria-labelledby="an-products-title">
          <header className="an-panel-head">
            <span className="an-step-badge">1</span>
            <div>
              <h2 id="an-products-title">Choose products</h2>
              <span className="muted small">{picked.length ? `${picked.length} of ${all.length} selected` : "None selected: the request can name them instead"}</span>
            </div>
            <span className="an-tools">
              <button type="button" className="link-btn" onClick={() => setPicked(all)}>Select all</button>
              {picked.length > 0 && <button type="button" className="link-btn" onClick={() => setPicked([])}>Clear</button>}
            </span>
          </header>
          <input className="input search" type="search" placeholder="Search products" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search products" />
          <div className="an-list">
            {!opts ? <p className="muted">Loading…</p> : Object.entries(groups).map(([cat, items]) => {
              const ids = items.filter((p) => p.reportable).map((p) => p.id);
              const allOn = ids.every((id) => picked.includes(id));
              return (
                <fieldset key={cat} className="an-group">
                  <legend>
                    <span>{cat}</span>
                    {ids.length > 0 && <button type="button" className="link-btn" onClick={() => toggleGroup(ids)}>{allOn ? "Unselect" : "Select"} {ids.length > 1 ? "all" : ""}</button>}
                  </legend>
                  {items.map((p) => {
                    const on = picked.includes(p.id);
                    const off = !p.reportable; // no consumer response yet: no PowerPoint
                    return (
                      <label key={p.id} className={`an-item${on ? " is-on" : ""}${off ? " is-disabled" : ""}`}
                        title={off ? "No consumer responses yet: a PowerPoint needs at least one" : undefined}>
                        <input type="checkbox" checked={on} disabled={off} onChange={() => toggle(p.id)} />
                        <span className="an-avatar" aria-hidden="true">{on ? "✓" : (p.name || "?")[0]}</span>
                        <span className="an-item-text">
                          <strong>{p.name}</strong>
                          <span className="muted">{off ? "No responses yet: not available" : `${p.analyzed} of ${p.responses} analyzed${p.rounds.length ? ` · Survey ${p.rounds.join(", ")}` : ""}`}</span>
                        </span>
                        <span className={`an-pill${off ? " is-empty" : ""}`}>
                          {p.responses} {p.responses === 1 ? "response" : "responses"}
                        </span>
                      </label>
                    );
                  })}
                </fieldset>
              );
            })}
            {opts && !Object.keys(groups).length && <p className="muted">No products match “{q}”.</p>}
          </div>
        </section>

        <section className="panel an-request" aria-labelledby="an-request-title">
          <header className="an-panel-head">
            <span className="an-step-badge">2</span>
            <div>
              <h2 id="an-request-title">Describe the deck</h2>
              <span className="muted small">Write what the PowerPoint should show, or start from an example below.</span>
            </div>
            <span className="an-file" aria-hidden="true">PPTX</span>
          </header>
          <div className={`an-scope${chosen.length ? "" : " is-empty"}`}>
            <span className="an-scope-label">Included</span>
            {chosen.length ? chosen.map((p) => (
              <button key={p.id} type="button" className="an-scope-chip" onClick={() => toggle(p.id)} aria-label={`Remove ${p.name}`}>
                {p.name} <span aria-hidden="true">×</span>
              </button>
            )) : <span className="muted small">No products chosen yet: pick them on the left, or name them in your request.</span>}
          </div>
          <ReportPrompt format="pptx" productIds={picked} autoFocus={false} dataVersion={dataVersion} />
        </section>
      </div>
    </section>
  );
}
