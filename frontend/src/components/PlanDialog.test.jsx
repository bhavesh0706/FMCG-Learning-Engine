import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { PlanDialog, planProblem } from "./ActionPlans";

describe("Survey plan: start and end dates are required", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("planProblem asks for the missing dates", () => {
    expect(planProblem({ target: "5" }, true, true)).toMatch(/start date and end date/);
    expect(planProblem({ target: "5", start_date: "2026-12-03" }, true, true)).toMatch(/end date/);
    expect(planProblem({ target: "5", end_date: "2026-12-16" }, true, true)).toMatch(/start date/);
    expect(planProblem({ target: "5", start_date: "2026-12-03", end_date: "2026-12-16" }, true, true)).toBe("");
  });

  it("the dialog marks both dates with a red star and saves nothing without them", () => {
    const create = vi.fn();
    render(<PlanDialog plan={null} title="Add a survey plan" nextCode="PLA001" create={create}
      onClose={() => {}} onSaved={() => {}} />);
    const stars = [...document.querySelectorAll(".ap-fields .field-label")]
      .filter((l) => /date/i.test(l.textContent)).map((l) => l.querySelector(".req")?.textContent);
    expect(stars).toEqual(["*", "*"]);
    fireEvent.change(document.querySelector(".ap-fields input[inputmode=numeric]"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Add plan" }));
    expect(screen.getByRole("alert").textContent).toMatch(/start date and end date/);
    expect(create).not.toHaveBeenCalled();
    expect(document.querySelectorAll(".ap-fields .field.has-error").length).toBe(2);
  });
});