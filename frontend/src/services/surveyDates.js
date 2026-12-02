/*
  Survey end date rule (Start survey): the survey must end strictly AFTER the day its last survey
  plan ends, so every plan keeps its full time to collect. A plan ending 8 Dec 2026 makes
  9 Dec 2026 the first day that can be chosen. The server checks the same rule
  (services/action_plans.check_survey_end) and reports the first allowed day as
  `earliest_end_date` on the project's plan page.

  Dates are "YYYY-MM-DD" strings in the person's own calendar (never UTC), compared as dates.
*/

const pad = (n) => String(n).padStart(2, "0");
const fromIso = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || "");
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
};
const toIso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** Today in the person's own calendar ("2026-12-02"), not in UTC. */
export const localTodayIso = (now = new Date()) => toIso(now);

/** The day after an ISO date ("2026-12-08" -> "2026-12-09"), across month and year ends. */
export function nextDayIso(iso) {
  const d = fromIso(iso);
  if (!d) return null;
  d.setDate(d.getDate() + 1);
  return toIso(d);
}

/** The survey plan that ends last ({ name, end_date }), or null when no plan has an end date. */
export function lastPlanEnd(plans = []) {
  return (plans || [])
    .filter((p) => fromIso(p?.end_date))
    .reduce((last, p) => (!last || p.end_date > last.end_date ? p : last), null);
}

/**
 * The first day the survey's end date may be: the server's `earliest_end_date` when given, otherwise
 * the day after the last plan ends; never before today. Returns "YYYY-MM-DD".
 */
export function earliestSurveyEnd(plans = [], serverEarliest = null, today = localTodayIso()) {
  const last = lastPlanEnd(plans);
  const fromPlans = fromIso(serverEarliest) ? serverEarliest : last ? nextDayIso(last.end_date) : null;
  return fromPlans && fromPlans > today ? fromPlans : today;
}

/** True when `value` is an allowed survey end date (empty = no end date, which is allowed). */
export const isAllowedSurveyEnd = (value, earliest) => !value || (Boolean(fromIso(value)) && value >= earliest);

/** "9 Dec 2026" for a "YYYY-MM-DD" date, read in the person's own calendar (no UTC shift). */
export function dayLabel(iso) {
  const d = fromIso(iso);
  return d ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
}
