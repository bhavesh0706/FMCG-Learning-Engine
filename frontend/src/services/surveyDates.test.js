import { describe, expect, it } from "vitest";
import { dayLabel, lastPlanEnd } from "./surveyDates";

const plans = [
  { name: "PLA001", end_date: "2026-12-03" },
  { name: "PLA002", end_date: "2026-12-16" },
  { name: "PLA003", end_date: null },
];

describe("the survey's end date (Kick off)", () => {
  it("is the end date of the plan that ends last, ignoring plans without an end date", () => {
    expect(lastPlanEnd(plans)).toMatchObject({ name: "PLA002", end_date: "2026-12-16" });
    expect(lastPlanEnd([{ name: "x", end_date: null }])).toBeNull();
    expect(lastPlanEnd([])).toBeNull();
  });

  it("is shown in the person's own calendar, without a UTC shift", () => {
    expect(dayLabel("2026-12-16")).toMatch(/16/);
    expect(dayLabel("2026-12-16")).toMatch(/2026/);
    expect(dayLabel("")).toBe("");
  });
});