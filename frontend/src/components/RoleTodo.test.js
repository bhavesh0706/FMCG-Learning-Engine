import { describe, expect, it } from "vitest";
import { newestFirst, timelineOf, timelineStatus } from "./RoleTodo";

describe("Assigned to you: order and timeline", () => {
  it("shows the newest project first (latest start date at the top), undated ones last", () => {
    const plans = [
      { product_name: "Old", start_date: "2026-11-01" },
      { product_name: "Undated" },
      { product_name: "New", start_date: "2026-12-08" },
      { product_name: "Mid", start_date: "2026-12-01" },
    ];
    expect(newestFirst(plans).map((p) => p.product_name)).toEqual(["New", "Mid", "Old", "Undated"]);
  });

  it("places today along the project's start → end", () => {
    const p = { start_date: "2026-12-01", end_date: "2026-12-11" };
    expect(timelineOf(p, new Date("2026-12-06T00:00:00"))).toMatchObject({ pct: 50, state: "running" });
    expect(timelineOf(p, new Date("2026-11-20T00:00:00"))).toMatchObject({ pct: 0, state: "upcoming" });
    expect(timelineOf(p, new Date("2026-12-20T00:00:00"))).toMatchObject({ pct: 100, state: "ended" });
    expect(timelineOf({ start_date: "2026-12-01" })).toBeNull();
  });

  it("says how much time is left, or that the project ended", () => {
    const p = { start_date: "2026-12-10", end_date: "2026-12-31" };
    const at = (d) => timelineStatus(timelineOf(p, new Date(`${d}T15:00:00`)));
    expect(at("2026-12-10")).toBe("21 days left");
    expect(at("2026-12-30")).toBe("1 day left");
    expect(at("2026-12-31")).toBe("Last day");
    expect(at("2027-01-05")).toMatch(/^Ended /);
    expect(at("2026-12-08")).toBe("Starts in 2 days");
    expect(timelineOf(p, new Date("2026-12-29T09:00:00")).soon).toBe(true);
    expect(timelineOf(p, new Date("2026-12-20T09:00:00")).soon).toBe(false);
  });
});
