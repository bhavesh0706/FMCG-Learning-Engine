import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("../services/orgApi", async (importOriginal) => ({
  ...(await importOriginal()),
  startProjectSurvey: vi.fn(async () => ({ started: { number: 1, target: 10, due_date: "2026-12-16" } })),
}));

import { startProjectSurvey } from "../services/orgApi";
import { KickOffDialog } from "./OrgPortal";

const project = { id: 14, project_code: "PRJ-0014", product: { name: "Piepale Biscuit" }, product_version: 1 };
const plan = {
  plans: [
    { id: 1, name: "PLA001", target: 6, cities: [], start_date: "2026-12-03", end_date: "2026-12-16" },
    { id: 2, name: "PLA002", target: 4, cities: [], start_date: "2026-12-03", end_date: "2026-12-10" },
  ],
  target: 10, total_target: 10, next_number: 1,
};

describe("Kick off: a Yes / No confirmation", () => {
  beforeEach(() => startProjectSurvey.mockClear());

  it("asks to confirm, with no date to choose, and shows the last plan's end date as the survey's end", () => {
    render(<KickOffDialog project={project} plan={plan} onClose={() => {}} onStarted={() => {}} />);
    expect(screen.getByText("Do you really want to kick off this project?")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /end date/i })).toBeNull();
    expect(document.querySelector(".kickoff-facts").textContent).toMatch(/16 Dec 2026|Dec 16, 2026/);
    expect(document.querySelector(".kickoff-facts").textContent).toMatch(/PLA001/);
    expect(screen.getByRole("button", { name: "No" })).toBeTruthy();
  });

  it("No closes without kicking off", () => {
    const onClose = vi.fn();
    render(<KickOffDialog project={project} plan={plan} onClose={onClose} onStarted={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "No" }));
    expect(onClose).toHaveBeenCalled();
    expect(startProjectSurvey).not.toHaveBeenCalled();
  });

  it("Yes kicks off the project (the server sets the end date)", async () => {
    const onStarted = vi.fn();
    render(<KickOffDialog project={project} plan={plan} onClose={() => {}} onStarted={onStarted} />);
    fireEvent.click(screen.getByRole("button", { name: "Yes, kick off" }));
    await waitFor(() => expect(startProjectSurvey).toHaveBeenCalledWith(14, {}));
    await waitFor(() => expect(onStarted).toHaveBeenCalledWith({ number: 1, target: 10, due_date: "2026-12-16" }));
  });
});