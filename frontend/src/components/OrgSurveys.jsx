import { useCallback, useEffect, useMemo, useState } from "react";
import Select from "./Select";
import KpiIcon from "./KpiIcon";
import Breadcrumb from "./Breadcrumb";
import { navigate, useRouteId } from "../services/navHistory";
import { getFeedbackById } from "../services/feedbackApi";
import { errorText, getOrgSurvey, listOrgSurveys } from "../services/nextApi";

/* Super Admin: the consumer feedback in survey reports an Admin approved and sent on
   (Survey history > Report approvals). Nothing appears here before that. */

function when(iso) {
  return iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
}

/* One survey, the way an Admin sees it: the full analysis page (read-only), with the
   Super Admin's review panel above it. */
function SurveyPage({ id, onBack }) {
  const [page, setPage] = useState({ Detail: null, record: null, error: "" });
  const [feedbackId, setFeedbackId] = useState(null);
  useEffect(() => {
    if (!feedbackId) return;
    let alive = true;
    Promise.all([import("../App"), getFeedbackById(feedbackId)])
      .then(([mod, record]) => alive && setPage({ Detail: mod.FeedbackDetail, record, error: "" }))
      .catch((err) => alive && setPage({ Detail: null, record: null, error: errorText(err, "The analysis couldn't be loaded.") }));
    return () => {
      alive = false;
    };
  }, [feedbackId]);
  const { Detail: FeedbackDetail, record } = page;
  return (
    <section className="feedback-detail">
      <Breadcrumb items={[{ label: "Surveys", onClick: onBack }, { label: `Survey #${id}` }]} />
      <div className="panel org-survey-review">
        <Detail id={id} onFeedback={setFeedbackId} compact />
      </div>
      {page.error && <p className="form-error" role="alert">{page.error}</p>}
      {FeedbackDetail && record && <FeedbackDetail record={record} readOnly onRecordUpdated={() => {}} />}
      {feedbackId && !record && !page.error && <p className="muted">Loading the analysis…</p>}
    </section>
  );
}

function Detail({ id, onFeedback, compact = false }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    getOrgSurvey(id).then((x) => { setD(x); onFeedback?.(x.feedback_id || null); })
      .catch((err) => setError(errorText(err, "Couldn't load the survey.")));
  }, [id, onFeedback]);
  if (!d) return <p className="muted">{error || "Loading…"}</p>;
  return (
    <div className="pc-detail">
      <p><strong>Customer:</strong> {[d.customer, d.city, d.country].filter(Boolean).join(", ")} ·{" "}
        {[d.respondent_type, d.audience && (d.audience === "internal" ? "Internal" : "External"), d.occupation, d.sec_class].filter(Boolean).join(" · ") || "No details"}</p>
      <p><strong>Survey #{d.response_id} · {d.product_name}</strong>{" "}
        <span className="status-chip is-ok">Approved By Admin</span></p>
      {!compact && d.analysis ? (
        <>
          <p><strong>Rating:</strong> {d.analysis.rating != null ? `${Number(d.analysis.rating).toFixed(1)} / 5` : "—"} · <strong>Sentiment:</strong> {d.analysis.sentiment || "—"}</p>
          {d.analysis.summary && <p><strong>Summary:</strong> {d.analysis.summary}</p>}
        </>
      ) : !d.analysis ? <p className="muted">Not analyzed yet.</p> : null}
      {d.answers?.length > 0 && (
        <ul className="pc-history">{d.answers.map((a, i) => <li key={i}><strong>{a.question}</strong> {a.value || "—"}</li>)}</ul>
      )}
      {!compact && d.analysis?.transcript && <p className="pc-transcript">{d.analysis.transcript}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  );
}

const PAGE_SIZES = [10, 20, 50, 0]; // 0 = all rows

// The report's overall sentiment (ai_service: Praise / Suggestion / Mixed / Neutral / Question).
const SENTIMENT = {
  praise: ["Praise", "is-ok", "positive"], positive: ["Positive", "is-ok", "positive"],
  suggestion: ["Suggestion", "is-act", "mixed"], mixed: ["Mixed", "is-act", "mixed"],
  complaint: ["Complaint", "is-neg", "negative"], negative: ["Negative", "is-neg", "negative"],
  neutral: ["Neutral", "is-neutral", "neutral"], question: ["Question", "is-neutral", "neutral"],
};
const moodOf = (s) => SENTIMENT[String(s.sentiment || "").toLowerCase()];
const SENTIMENT_FILTERS = [
  ["all", "All Sentiments"], ["positive", "Positive"], ["mixed", "Mixed"], ["negative", "Negative"], ["neutral", "Neutral"],
];
const SORTS = {
  newest: ["Newest first", (a, b) => String(b.created_at || "").localeCompare(String(a.created_at || ""))],
  oldest: ["Oldest first", (a, b) => String(a.created_at || "").localeCompare(String(b.created_at || ""))],
  high: ["Highest rating", (a, b) => (b.rating ?? -1) - (a.rating ?? -1)],
  low: ["Lowest rating", (a, b) => (a.rating ?? 99) - (b.rating ?? 99)],
};
const initials = (name) => (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const ratingTone = (r) => (r >= 4 ? "positive" : r >= 3 ? "mixed" : "negative");

function Stars({ rating }) {
  if (rating == null) return <span className="muted">—</span>;
  const v = Math.max(0, Math.min(5, Number(rating)));
  return (
    <span className={`rating-stars tone-${ratingTone(v)} is-compact`}>
      <span className="rating-stars-icons" role="img" aria-label={`${v.toFixed(1)} out of 5`}>
        <span className="rating-stars-base" aria-hidden="true">★★★★★</span>
        <span className="rating-stars-fill" aria-hidden="true" style={{ width: `${(v / 5) * 100}%` }}>★★★★★</span>
      </span>
      <strong className="rating-value">{v.toFixed(1)}<span> / 5</span></strong>
    </span>
  );
}

export default function OrgSurveys() {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [prod, setProd] = useState("");
  const [mood, setMood] = useState("all");
  const [sort, setSort] = useState("newest");
  const [pageNo, setPageNo] = useState(1);
  const [size, setSize] = useState(20);
  const page = useRouteId("surveys"); // the survey opened as a full page lives in the address (#/surveys/12)
  const [state, setState] = useState({ loading: true, error: "", surveys: [], counts: {} });
  const load = useCallback(async () => {
    setState((s) => ({ ...s, loading: true }));
    try {
      const res = await listOrgSurveys();
      setState({ loading: false, error: "", surveys: res.surveys || [], counts: res.counts || {} });
    } catch (err) {
      setState((s) => ({ ...s, loading: false, error: errorText(err, "Surveys couldn't be loaded.") }));
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setPageNo(1); }, [q, cat, prod, mood, sort, size]);
  // Categories and their products, from the surveys listed (only products that have surveys)
  const catalog = useMemo(() => {
    const cats = new Map();
    for (const s of state.surveys) {
      const c = s.category_name || "Other";
      if (!cats.has(c)) cats.set(c, new Map());
      if (s.product_id != null) cats.get(c).set(String(s.product_id), s.product_name || `Product ${s.product_id}`);
    }
    return [...cats.entries()].sort(([a], [b]) => a.localeCompare(b))
      .map(([name, prods]) => ({ name, products: [...prods.entries()].sort((a, b) => a[1].localeCompare(b[1])) }));
  }, [state.surveys]);
  const productOptions = (cat ? catalog.filter((c) => c.name === cat) : catalog).flatMap((c) => c.products);
  const kpis = useMemo(() => {
    const all = state.surveys;
    const tally = { positive: 0, mixed: 0, negative: 0 };
    for (const s of all) { const m = moodOf(s); if (m && tally[m[2]] != null) tally[m[2]] += 1; }
    return {
      total: all.length,
      people: new Set(all.map((s) => s.executive_name).filter(Boolean)).size,
      tally,
      positivePct: all.length ? Math.round((tally.positive / all.length) * 100) : 0,
      products: new Set(all.map((s) => s.product_id).filter((x) => x != null)).size,
      cities: new Set(all.map((s) => String(s.city || "").trim().toLowerCase()).filter(Boolean)).size,
      countries: new Set(all.map((s) => String(s.country || "").trim().toLowerCase()).filter(Boolean)).size,
      categories: new Set(all.map((s) => s.category_name).filter(Boolean)).size,
    };
  }, [state.surveys]);
  const scoped = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return state.surveys.filter((s) => (!cat || (s.category_name || "Other") === cat)
      && (!prod || String(s.product_id) === prod)
      && (!needle || [s.product_name, s.category_name, s.executive_name, s.city, s.summary, `#${s.response_id}`]
        .some((v) => String(v || "").toLowerCase().includes(needle))));
  }, [state.surveys, q, cat, prod]);
  const moodCount = (k) => (k === "all" ? scoped.length : scoped.filter((s) => moodOf(s)?.[2] === k).length);
  const rows = useMemo(
    () => scoped.filter((s) => mood === "all" || moodOf(s)?.[2] === mood).sort(SORTS[sort][1]),
    [scoped, mood, sort],
  );
  if (page) return <SurveyPage id={page} onBack={() => navigate("surveys")} />;
  const per = size > 0 ? size : Math.max(rows.length, 1);
  const pages = Math.max(1, Math.ceil(rows.length / per));
  const current = Math.min(pageNo, pages);
  const start = (current - 1) * per;
  const pageRows = rows.slice(start, start + per);
  const open = (s) => { navigate(`surveys/${s.response_id}`); window.scrollTo(0, 0); };
  return (
    <section className="pc org-surveys" aria-labelledby="org-surveys-title">
      <div className="home-head">
        <div className="page-heading">
          <h1 id="org-surveys-title">Surveys</h1>
        </div>
      </div>
      {!state.loading && !state.error && (
        <div className="home-stats page-kpis">
          <div className="h-stat kpi-card tone-brand">
            <KpiIcon name="responses" />
            <span className="h-stat-label">Surveys</span>
            <span className="h-stat-value">{kpis.total}</span>
            <span className="h-stat-note">by {kpis.people} survey {kpis.people === 1 ? "person" : "persons"}</span>
          </div>
          <div className="h-stat kpi-card tone-teal">
            <KpiIcon name="coverage" />
            <span className="h-stat-label">Cities Covered</span>
            <span className="h-stat-value">{kpis.cities}</span>
            <span className="h-stat-note">in {kpis.countries || 1} {kpis.countries > 1 ? "countries" : "country"}</span>
          </div>
          <div className="h-stat kpi-card tone-pos">
            <KpiIcon name="sentiment" />
            <span className="h-stat-label">Positive Feedback</span>
            <span className="h-stat-value">{kpis.positivePct}%</span>
            <span className="h-stat-note">{kpis.tally.positive} positive · {kpis.tally.mixed} mixed · {kpis.tally.negative} negative</span>
          </div>
          <div className="h-stat kpi-card tone-violet">
            <KpiIcon name="products" />
            <span className="h-stat-label">Products</span>
            <span className="h-stat-value">{kpis.products}</span>
            <span className="h-stat-note">in {kpis.categories} {kpis.categories === 1 ? "category" : "categories"}</span>
          </div>
        </div>
      )}
      <section className="panel home-products">
        <div className="table-toolbar">
          <input type="search" className="search" placeholder="Search product, survey person, city or summary" value={q}
            onChange={(e) => setQ(e.target.value)} aria-label="Search surveys" />
          <Select className="input toolbar-select" value={cat} aria-label="Category" title="Category"
            onChange={(e) => { setCat(e.target.value); setProd(""); }}>
            <option value="">All categories</option>
            {catalog.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
          </Select>
          <Select className="input toolbar-select" value={prod} aria-label="Product" title="Product" onChange={(e) => setProd(e.target.value)}>
            <option value="">All products</option>
            {productOptions.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </Select>
          <Select className="input toolbar-select" value={mood} aria-label="Sentiment" title="Sentiment" onChange={(e) => setMood(e.target.value)}>
            {SENTIMENT_FILTERS.map(([k, label]) => <option key={k} value={k}>{`${label} (${moodCount(k)})`}</option>)}
          </Select>
          <Select className="input toolbar-select" value={sort} aria-label="Sort" title="Sort" onChange={(e) => setSort(e.target.value)}>
            {Object.entries(SORTS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
          </Select>
        </div>
        {state.error && <p className="form-error" role="alert">{state.error}</p>}
        {state.loading ? <p className="muted table-empty">Loading…</p> : rows.length === 0 ? (
          <div className="table-empty pc-empty-in">
            <strong>{state.surveys.length ? "No surveys match these filters" : "No surveys here yet"}</strong>
            {!state.surveys.length && <p className="muted">Surveys appear once the Admin approves a survey's report and sends it to you.</p>}
          </div>
        ) : (
          <>
            <div className="table-wrap">
              <table className="data-table org-surveys-table">
                <caption className="visually-hidden">Surveys in the reports the Admin sent you</caption>
                <thead>
                  <tr>
                    <th scope="col">Product</th>
                    <th scope="col">Survey Person</th>
                    <th scope="col">Date</th>
                    <th scope="col">Rating</th>
                    <th scope="col">Sentiment</th>
                    <th scope="col">Summary</th>
                    <th scope="col"><span className="visually-hidden">Open</span></th>
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((s) => {
                    const m = moodOf(s);
                    return (
                      <tr key={s.response_id} className="is-clickable" onClick={() => open(s)}>
                        <td>
                          <strong>{s.product_name}</strong>
                          <span className="cell-sub">{[s.category_name, s.recipe_version && `Recipe v${s.recipe_version}`, `#${s.response_id}`].filter(Boolean).join(" · ")}</span>
                        </td>
                        <td>
                          <span className="sv-person">
                            <span className="sv-avatar" aria-hidden="true">{initials(s.executive_name)}</span>
                            <span>
                              <strong>{s.executive_name || "Survey person"}</strong>
                              <span className="cell-sub">{[s.city, s.country].filter(Boolean).join(", ") || "—"}</span>
                            </span>
                          </span>
                        </td>
                        <td className="nowrap">{when(s.created_at)}</td>
                        <td className="nowrap"><Stars rating={s.rating} /></td>
                        <td>{m ? <span className={`status-chip ${m[1]}`}>{m[0]}</span> : <span className="muted">—</span>}</td>
                        <td><span className="org-sv-summary">{s.summary || <span className="muted">Not analyzed yet.</span>}</span></td>
                        <td className="nowrap">
                          <button type="button" className="btn btn-secondary btn-sm" onClick={(e) => { e.stopPropagation(); open(s); }}>Open Report</button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <nav className="pager" aria-label="Surveys pages">
              <span className="muted">Showing {rows.length ? start + 1 : 0}–{Math.min(start + per, rows.length)} of {rows.length}</span>
              <div className="pager-controls">
                <div className="pager-size">
                  <label htmlFor="org-sv-size">Rows per page</label>
                  <Select id="org-sv-size" className="select select-sm" value={size} onChange={(e) => setSize(Number(e.target.value))}>
                    {PAGE_SIZES.map((n) => <option key={n} value={n}>{n > 0 ? n : "All"}</option>)}
                  </Select>
                </div>
                <div className="pager-buttons">
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPageNo(current - 1)} disabled={current <= 1}>Previous</button>
                  <span className="pager-page" aria-current="page">Page {current} of {pages}</span>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPageNo(current + 1)} disabled={current >= pages}>Next</button>
                </div>
              </div>
            </nav>
          </>
        )}
      </section>
    </section>
  );
}
