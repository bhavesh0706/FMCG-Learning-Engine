import { useCallback, useEffect, useMemo, useState } from "react";
import { useCan } from "../services/permissions";
import { approveReport, errorText, listReportReviews } from "../services/nextApi";
import { confirmDialog } from "./ConfirmDialog";
import Select from "./Select";

/* Admin: the consolidated report of each survey that has ended. The Super Admin sees a report only
   after an Admin approves it here and sends it on (a confirmation popup asks first). The report holds
   only feedback approved in All surveys; if feedback is approved or rejected later, the report
   changes and waits here again. */
const FILTERS = [["todo", "To Approve"], ["sent", "Sent To Super Admin"]];
const TONE = { waiting: "warn", changed: "warn", sent: "ok" };

function when(iso) {
  return iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "";
}

function ReportCard({ r, onDone, onOpen }) {
  const { can } = useCan(); // actions iAppsControl allows (all of them unless it enforces permissions)
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async () => {
    const ok = await confirmDialog({
      title: "Send this report to the Super Admin?",
      message: `${r.product_name} · Survey ${r.round}: the consolidated report of ${r.report_count} approved consumer `
        + `response${r.report_count === 1 ? "" : "s"}${r.rating != null ? `, rating ${Number(r.rating).toFixed(1)} / 5` : ""}. `
        + "Once sent, the Super Admin can see it."
        + (r.waiting_feedback ? ` ${r.waiting_feedback} feedback still waiting for your approval won't be in it.` : ""),
      confirmLabel: "Yes, Send To Super Admin",
      cancelLabel: "Cancel",
    });
    if (!ok) return;
    setBusy(true);
    setError("");
    try {
      await approveReport(r.round_id);
      onDone();
    } catch (err) {
      setError(errorText(err, "The report couldn't be sent. Try again."));
      setBusy(false);
    }
  };
  const todo = r.state !== "sent";
  return (
    <article className="panel pc-card">
      <header className="pc-head">
        <div>
          <strong>{r.product_name} · Survey {r.round}</strong>
          <span className="muted">
            {[r.category_name, r.recipe_version && `Recipe v${r.recipe_version}`, r.closed_at && `ended ${when(r.closed_at)}`].filter(Boolean).join(" · ")}
          </span>
        </div>
        <span className={`status-chip is-${TONE[r.state] || "neutral"}`}>{r.label}</span>
      </header>
      <p className="pc-line">
        <strong>{r.report_count} approved consumer response{r.report_count === 1 ? "" : "s"}</strong>
        {r.rating != null && <> · <strong>{Number(r.rating).toFixed(1)} / 5</strong></>}
        <span className="muted"> · {r.done} of {r.target} surveyed</span>
      </p>
      {todo && r.waiting_feedback > 0 && (
        <p className="pc-note">
          {r.waiting_feedback} feedback of this survey {r.waiting_feedback === 1 ? "is" : "are"} still waiting for your approval in All Surveys, so {r.waiting_feedback === 1 ? "it isn't" : "they aren't"} in this report yet.
        </p>
      )}
      {r.state === "changed" && <p className="pc-note">Feedback was approved or rejected after you sent it, so the report changed. Send the updated report again.</p>}
      {r.state === "sent" && <p className="muted pc-line">Sent by {r.approved_by || "an Admin"} on {when(r.approved_at)}.</p>}
      <div className="pc-actions">
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpen?.(r.product_id, r.round)}>View Report</button>
        {todo && can("fmcg.report.approve") && (
          <button type="button" className="btn btn-primary btn-sm" disabled={busy || r.updating}
            title={r.updating ? "The report is being updated with the latest approved feedback." : undefined}
            onClick={send}>
            {busy ? "Sending…" : r.updating ? "Updating Report…" : "Approve & Send To Super Admin"}
          </button>
        )}
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </article>
  );
}

export default function ReportReviews({ onCounts, onOpenReport }) {
  const [filter, setFilter] = useState("todo");
  const [state, setState] = useState({ loading: true, error: "", reports: [], counts: {} });
  const load = useCallback(async () => {
    setState((s) => ({ ...s, loading: true, error: "" }));
    try {
      const res = await listReportReviews();
      setState({ loading: false, error: "", reports: res.reports || [], counts: res.counts || {} });
      onCounts?.(res.counts || {});
    } catch (err) {
      setState((s) => ({ ...s, loading: false, error: errorText(err, "Report approvals couldn't be loaded.") }));
    }
  }, [onCounts]);
  useEffect(() => { load(); }, [load]);
  // A report still being rebuilt: check again shortly so its button turns on by itself.
  const updating = state.reports.some((r) => r.updating && r.state !== "sent");
  useEffect(() => {
    if (!updating) return undefined;
    const t = setTimeout(load, 8000);
    return () => clearTimeout(t);
  }, [updating, load]);
  const [q, setQ] = useState("");
  const [product, setProduct] = useState("all");
  const productNames = useMemo(
    () => [...new Set(state.reports.map((r) => r.product_name).filter(Boolean))].sort(),
    [state.reports],
  );
  const inStatus = state.reports.filter((r) => (filter === "sent" ? r.state === "sent" : r.state !== "sent"));
  const needle = q.trim().toLowerCase();
  const rows = inStatus.filter((r) => (product === "all" || r.product_name === product)
    && (!needle || [r.product_name, r.category_name, `survey ${r.round}`, r.approved_by]
      .some((v) => String(v || "").toLowerCase().includes(needle))));
  return (
    <section className="pc" aria-label="Report approvals">
      <p className="muted pc-intro">
        When a survey ends, its consolidated report (only the feedback you approved in All Surveys) waits here.
        The Super Admin sees it only after you approve and send it.
      </p>
      <div className="panel home-products pc-panel">
        <div className="table-toolbar">
          <input type="search" className="search" placeholder="Search product, category or survey" value={q}
            onChange={(e) => setQ(e.target.value)} aria-label="Search report approvals" />
          <Select className="input toolbar-select" value={product} onChange={(e) => setProduct(e.target.value)} aria-label="Filter by product">
            <option value="all">All products</option>
            {productNames.map((p) => <option key={p} value={p}>{p}</option>)}
          </Select>
          <Select className="input toolbar-select" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Approval status" title="Approval status">
            {FILTERS.map(([key, label]) => (
              <option key={key} value={key}>
                {`${label} (${key === "todo" ? state.counts.pending_admin ?? 0 : state.counts.sent ?? 0})`}
              </option>
            ))}
          </Select>
        </div>
        {state.error && <p className="form-error" role="alert">{state.error}</p>}
        {state.loading && !state.reports.length ? <p className="muted table-empty">Loading…</p> : rows.length === 0 ? (
          <div className="table-empty pc-empty-in">
            <strong>{inStatus.length ? "No reports match these filters" : filter === "todo" ? "No reports waiting for approval" : "No reports sent yet"}</strong>
            {!inStatus.length && filter === "todo" && <p className="muted">A survey's report appears here once the survey has ended and has approved feedback.</p>}
          </div>
        ) : (
          <div className="pc-list">{rows.map((r) => <ReportCard key={r.round_id} r={r} onDone={load} onOpen={onOpenReport} />)}</div>
        )}
      </div>
    </section>
  );
}
