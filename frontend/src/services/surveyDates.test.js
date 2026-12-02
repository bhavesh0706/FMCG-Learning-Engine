import { describe, expect, it } from "vitest";
import { earliestSurveyEnd, isAllowedSurveyEnd, lastPlanEnd, localTodayIso, nextDayIso } from "./surveyDates";

const plans = [
  { name: "PLA001", end_date: "2026-12-03" },
  { name: "PLA002", end_date: "2026-12-08" },
  { name: "PLA003", end_date: null },
];

describe("survey end date rule (Start survey)", () => {
  it("finds the plan that ends last, ignoring plans without an end date", () => {
    expect(lastPlanEnd(plans)).toMatchObject({ name: "PLA002", end_date: "2026-12-08" });
    expect(lastPlanEnd([{ name: "x", end_date: null }])).toBeNull();
    expect(lastPlanEnd([])).toBeNull();
  });

  it("a plan ending 8 Dec 2026 makes 9 Dec 2026 the first allowed day (not 8 Dec)", () => {
    expect(earliestSurveyEnd(plans, null, "2026-12-02")).toBe("2026-12-09");
  });

  it("works for every project's own dates, across month and year ends", () => {
    expect(nextDayIso("2026-11-30")).toBe("2026-12-01");
    expect(nextDayIso("2026-12-31")).toBe("2027-01-01");
    expect(nextDayIso("2028-02-28")).toBe("2028-02-29"); // leap year
    expect(earliestSurveyEnd([{ name: "a", end_date: "2027-01-31" }], null, "2026-12-02")).toBe("2027-02-01");
  });

  it("uses the server's earliest_end_date when given", () => {
    expect(earliestSurveyEnd(plans, "2026-12-15", "2026-12-02")).toBe("2026-12-15");
  });

  it("never allows a day in the past, and with no plan end the minimum is today", () => {
    expect(earliestSurveyEnd([{ name: "old", end_date: "2026-11-01" }], null, "2026-12-02")).toBe("2026-12-02");
    expect(earliestSurveyEnd([], null, "2026-12-02")).toBe("2026-12-02");
  });

  it("refuses the plan's end day and earlier days; an empty end date is allowed", () => {
    const earliest = earliestSurveyEnd(plans, null, "2026-12-02");
    expect(isAllowedSurveyEnd("2026-12-07", earliest)).toBe(false);
    expect(isAllowedSurveyEnd("2026-12-08", earliest)).toBe(false);
    expect(isAllowedSurveyEnd("2026-12-09", earliest)).toBe(true);
    expect(isAllowedSurveyEnd("2027-01-15", earliest)).toBe(true);
    expect(isAllowedSurveyEnd("", earliest)).toBe(true);
    expect(isAllowedSurveyEnd("not-a-date", earliest)).toBe(false);
  });

  it("today is the person's own calendar day, not UTC", () => {
    // 00:30 on 3 Dec in India is still 2 Dec in UTC: the person's day is 3 Dec.
    const lateNightIndia = new Date(2026, 11, 3, 0, 30);
    expect(localTodayIso(lateNightIndia)).toBe("2026-12-03");
  });
});
