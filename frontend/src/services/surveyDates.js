/*
  Survey end date (Kick off): the project's survey ends on the end date of its LAST survey plan.
  Every survey plan has a start and an end date, so nothing is chosen when the project kicks off;
  the server sets the same date (api/projects.py, survey_end_date on the plan page).

  Dates are "YYYY-MM-DD" strings in the person's own calendar (never UTC), compared as dates.
*/

const fromIso = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || "");
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
};

/** The survey plan that ends last ({ name, end_date }), or null when no plan has an end date. */
export function lastPlanEnd(plans = []) {
  return (plans || [])
    .filter((p) => fromIso(p?.end_date))
    .reduce((last, p) => (!last || p.end_date > last.end_date ? p : last), null);
}

/** "9 Dec 2026" for a "YYYY-MM-DD" date, read in the person's own calendar (no UTC shift). */
export function dayLabel(iso) {
  const d = fromIso(iso);
  return d ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
}