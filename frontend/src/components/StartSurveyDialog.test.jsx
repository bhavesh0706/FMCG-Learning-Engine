import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("../services/orgApi", async (importOriginal) => ({
  ...(await importOriginal()),
  startProjectSurvey: vi.fn(async () => ({ started: { number: 1, target: 10 } })),
}));

import { startProjectSurvey } from "../services/orgApi";
import { StartSurveyDialog } from "./OrgPortal";

const project = { id: 12, project_code: "PRJ-0012", product: { name: "Shuheli wheat flour" }, product_version: 1 };
const planEnding = (end, extra = {}) => ({
  plans: [{ id: 1, name: "PLA001", target: 10, cities: [], start_date: "2026-12-02", end_date: end }],
  target: 10, total_target: 10, next_number: 1, ...extra,
});

function openCalendar() {
  fireEvent.click(screen.getByRole("button", { name: /^Survey end date/ }));
  return screen.getByRole("grid");
}
const day = (grid, n) => within(grid).getAllByRole("button").find((b) => b.textContent === String(n));

describe("Start survey: the end date picker", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 2, 11, 0)); // 2 Dec 2026, as in the reported case
    startProjectSurvey.mockClear();
  });
  afterEach(() => vi.useRealTimers());

  it("survey plan ends 8 Dec 2026: 8 Dec and every earlier day are disabled, 9 Dec onwards can be chosen", () => {
    render(<StartSurveyDialog project={project} plan={planEnding("2026-12-08")} onClose={() => {}} onStarted={() => {}} />);
    const grid = openCalendar();
    for (const n of [1, 2, 7, 8]) expect(day(grid, n).disabled).toBe(true);
    for (const n of [9, 10, 31]) expect(day(grid, n).disabled).toBe(false);
  });

  it("uses each project's own plan end (no fixed date): a plan ending 20 Dec opens 21 Dec", () => {
    render(<StartSurveyDialog project={project} plan={planEnding("2026-12-20")} onClose={() => {}} onStarted={() => {}} />);
    const grid = openCalendar();
    expect(day(grid, 20).disabled).toBe(true);
    expect(day(grid, 21).disabled).toBe(false);
  });

  it("follows the server's earliest_end_date when the page has it", () => {
    render(<StartSurveyDialog project={project} plan={planEnding("2026-12-08", { earliest_end_date: "2026-12-09" })} onClose={() => {}} onStarted={() => {}} />);
    const grid = openCalendar();
    expect(day(grid, 8).disabled).toBe(true);
    expect(day(grid, 9).disabled).toBe(false);
  });

  it("sends the chosen allowed date (9 Dec) to the server when the survey starts", async () => {
    render(<StartSurveyDialog project={project} plan={planEnding("2026-12-08")} onClose={() => {}} onStarted={() => {}} />);
    fireEvent.click(day(openCalendar(), 9));
    fireEvent.click(screen.getByRole("button", { name: "Start survey" }));
    await waitFor(() => expect(startProjectSurvey).toHaveBeenCalledTimes(1));
    expect(startProjectSurvey).toHaveBeenCalledWith(12, { due_date: "2026-12-09", note: null });
  });

  it("the end date is required: it is marked with a red star, and Start without it shows why and sends nothing", async () => {
    render(<StartSurveyDialog project={project} plan={planEnding("2026-12-08")} onClose={() => {}} onStarted={() => {}} />);
    const star = document.querySelector("#start-end-label .req");
    expect(star && star.textContent).toBe("*");
    expect(document.querySelector("#start-end-label").textContent).not.toMatch(/optional/i);
    fireEvent.click(screen.getByRole("button", { name: "Start survey" }));
    expect(screen.getByRole("alert").textContent).toMatch(/Choose the survey end date/);
    expect(startProjectSurvey).not.toHaveBeenCalled();
    // choosing a date clears the message and the survey starts
    fireEvent.click(day(openCalendar(), 10));
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Start survey" }));
    await waitFor(() => expect(startProjectSurvey).toHaveBeenCalledWith(12, { due_date: "2026-12-10", note: null }));
  });
});