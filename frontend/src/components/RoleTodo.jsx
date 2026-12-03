import { useEffect, useState } from "react";
import { adminTeamTodo } from "../services/orgApi";
import { dayLabel } from "../services/surveyDates";

/*
  What each role has to do next, in the same style as the Super Admin's "Complete your setup":
    Admin:          AllocateTeamSection - projects whose survey plans still need a team (each plan a step)
    Survey person:  AssignedToYou       - projects kicked off with plans assigned to them, with the
                                          responses they still have to take
  Backend: GET /admin/projects/team-todo, GET /my/action-plans.
*/

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function Progress({ done, total, label }) {
  const pct = total ? Math.min(100, Math.round((100 * done) / total)) : 0;
  return (
    <div className="wf-progress" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done} aria-label={label}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

/** Admin dashboard: allocate the team of every survey plan the Super Admin added. */
export function AllocateTeamSection({ onOpenProject }) {
  const [state, setState] = useState({ loading: true, items: [], error: "" });
  const [open, setOpen] = useState(null);
  useEffect(() => {
    let alive = true;
    adminTeamTodo()
      .then((d) => alive && setState({ loading: false, items: d?.items || [], error: "" }))
      .catch(() => alive && setState({ loading: false, items: [], error: "The projects to staff couldn't be loaded." }));
    return () => { alive = false; };
  }, []);
  const { items } = state;
  if (state.loading || (!items.length && !state.error)) return null;
  return (
    <section className="panel org-panel wf-panel role-todo" aria-labelledby="team-todo-title">
      <div className="org-panel-head">
        <div>
          <h2 id="team-todo-title">Allocate your team</h2>
          <p className="muted small org-panel-sub">
            {state.error || `${plural(items.length, "project")} with survey plans waiting for survey persons · allocate each plan's team and share its responses`}
          </p>
        </div>
      </div>
      <ul className="wf-list">
        {items.map((it) => (
          <li key={it.key} className="wf-item">
            <div className="wf-item-head">
              <div>
                <strong>{it.project.code} · {it.project.name}</strong>
                <span className="muted small"> · {it.product.name} · {it.category.name} · recipe v{it.version}
                  {it.end_date ? ` · ends ${dayLabel(it.end_date)}` : ""}</span>
              </div>
              <span className={`status-chip ${it.kicked_off ? "is-live" : "is-warn"}`}>{it.status}</span>
            </div>
            <Progress done={it.done} total={it.total} label={`${it.done} of ${it.total} survey plans staffed`} />
            <div className="wf-next">
              <span className="muted small">
                {it.done} of {plural(it.total, "plan")} staffed{it.next ? ` · next: ${it.next.label}. ${it.next.detail}` : ""}
              </span>
              <span className="wf-next-actions">
                <button type="button" className="link-btn" onClick={() => setOpen(open === it.key ? null : it.key)} aria-expanded={open === it.key}>
                  {open === it.key ? "Hide plans" : "All plans"}
                </button>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => onOpenProject(it.project.id)}>Allocate team</button>
              </span>
            </div>
            {open === it.key && (
              <ol className="wf-steps">
                {it.steps.map((s) => (
                  <li key={s.key} className={`wf-step ${s.done ? "is-done" : "is-todo"}`}>
                    <span className="wf-dot" aria-hidden="true">{s.done ? "✓" : ""}</span>
                    <div>
                      <strong>{s.label}</strong>
                      <span className="visually-hidden">{s.done ? " staffed" : " to staff"}</span>
                      <p className="muted small">{s.detail}</p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Survey person (Take survey page): the projects assigned to them that are collecting now, as a
    compact list (one short row each, the first three shown) so the product pickers stay in view. */
export function AssignedToYou({ plans = [], onTake, disabled = false, limit = 3 }) {
  const [all, setAll] = useState(false);
  if (!plans.length) return null;
  const left = (p) => (p.my_target ? Math.max(0, p.my_target - (p.my_done || 0)) : null);
  // Still to take first; then the ones whose share is done
  const sorted = [...plans].sort((a, b) => (left(b) ? 1 : 0) - (left(a) ? 1 : 0));
  const shown = all || !limit ? sorted : sorted.slice(0, limit);
  return (
    <section className="assigned-compact" aria-labelledby="assigned-title">
      <div className="assigned-head">
        <h2 id="assigned-title">Assigned to you</h2>
        <span className="muted small">{plural(plans.length, "project")} collecting · pick one to fill in the product</span>
      </div>
      <ul className="assigned-list">
        {shown.map((p) => {
          const remaining = left(p);
          const finished = remaining === 0;
          const pct = p.my_target ? Math.min(100, Math.round((100 * (p.my_done || 0)) / p.my_target)) : 0;
          const until = p.due_date || p.end_date;
          return (
            <li key={`${p.product_id}-${p.round}`} className={finished ? "is-done" : ""}>
              <span className="assigned-main">
                <strong title={p.project?.name || p.product_name}>{p.project ? `${p.project.code} · ${p.project.name}` : p.product_name}</strong>
                <span className="muted small">{p.product_name}{p.recipe_version ? ` · v${p.recipe_version}` : ""}
                  {p.cities?.length ? ` · ${p.cities.join(", ")}` : ""}{until ? ` · until ${dayLabel(until)}` : ""}</span>
              </span>
              <span className="assigned-count" title={`${p.my_done || 0} of ${p.my_target || "?"} responses taken`}>
                <span className="assigned-bar" aria-hidden="true"><span style={{ width: `${pct}%` }} /></span>
                {p.my_target ? `${p.my_done || 0}/${p.my_target}` : `${p.my_done || 0}`}
              </span>
              {finished
                ? <span className="status-chip is-ok">Done</span>
                : <button type="button" className="btn btn-primary btn-sm" disabled={disabled} onClick={() => onTake(p)}>Take</button>}
            </li>
          );
        })}
      </ul>
      {limit > 0 && sorted.length > limit && (
        <button type="button" className="link-btn assigned-more" onClick={() => setAll(!all)} aria-expanded={all}>
          {all ? "Show fewer" : `Show all ${sorted.length}`}
        </button>
      )}
    </section>
  );
}