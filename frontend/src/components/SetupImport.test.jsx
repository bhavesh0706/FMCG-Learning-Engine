import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("../services/setupImportApi", async (importOriginal) => ({
  ...(await importOriginal()),
  checkSetupFile: vi.fn(),
  importSetupFile: vi.fn(),
  downloadSetupTemplate: vi.fn(async () => {}),
  downloadSetupErrors: vi.fn(async () => {}),
}));

import { checkSetupFile, downloadSetupErrors, downloadSetupTemplate, importSetupFile } from "../services/setupImportApi";
import SetupImportDialog from "./SetupImport";

const summary = {
  counts: { categories: 2, categories_reused: 1, products: 3, recipes: 3, standards: 4, questions: 15, projects: 2, plans: 4, new_ingredients: 0 },
  categories: [{ id: 1, name: "Snacks", code: "CAT-0007", new: true }, { id: 2, name: "Beverage", code: "CAT-0002", new: false }],
  products: [{ id: 5, name: "Masala Peanuts", sku: "SNK-01", category: "Snacks", recipe: { version: 1, code: "RCP-0010" }, questions: 5 }],
  projects: [{ id: 9, code: "PRJ-0009", name: "Peanuts launch", product: "Masala Peanuts", plans: 2, ready_to_kick_off: true }],
};
const xlsx = new File(["x"], "setup.xlsx", { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
const pick = (file = xlsx) => fireEvent.change(screen.getByLabelText("Excel file to import"), { target: { files: [file] } });

describe("Import From Excel", () => {
  beforeEach(() => {
    checkSetupFile.mockReset();
    importSetupFile.mockReset();
    downloadSetupErrors.mockClear();
    downloadSetupTemplate.mockClear();
  });

  it("downloads the template, and checks only an .xlsx file", async () => {
    render(<SetupImportDialog onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Download Template" }));
    expect(downloadSetupTemplate).toHaveBeenCalled();
    const check = screen.getByRole("button", { name: "Check File" });
    expect(check.disabled).toBe(true);
    pick(new File(["a,b"], "setup.csv", { type: "text/csv" }));
    expect(screen.getByRole("alert").textContent).toMatch(/\.xlsx/);
    expect(screen.getByRole("button", { name: "Check File" }).disabled).toBe(true);
    pick();
    await waitFor(() => expect(screen.getByRole("button", { name: "Check File" }).disabled).toBe(false));
  });

  it("lists the problems by sheet, row and column, and offers the marked file", async () => {
    checkSetupFile.mockResolvedValue({ ok: false, summary: null, errors: [
      { sheet: "Products", row: 7, column: "Product Code", message: "SNK-01 already exists." },
      { sheet: "Survey Plans", row: 3, column: "Start Date", message: "The start date can't be in the past." },
    ] });
    render(<SetupImportDialog onClose={() => {}} />);
    pick();
    fireEvent.click(screen.getByRole("button", { name: "Check File" }));
    await waitFor(() => expect(screen.getByText("SNK-01 already exists.")).toBeTruthy());
    expect(screen.getByText("2 Problems Found.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Products" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Survey Plans" })).toBeTruthy();
    expect(screen.getByText("Product Code")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save & Next" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Download File With Errors Marked" }));
    expect(downloadSetupErrors).toHaveBeenCalledWith(xlsx);
  });

  it("previews what will be created, then imports on confirm and links to each record", async () => {
    checkSetupFile.mockResolvedValue({ ok: true, errors: [], summary });
    importSetupFile.mockResolvedValue({ ok: true, errors: [], summary });
    const onImported = vi.fn();
    render(<SetupImportDialog onClose={() => {}} onImported={onImported} />);
    pick();
    fireEvent.click(screen.getByRole("button", { name: "Check File" }));
    await waitFor(() => expect(screen.getByText(/The File Is Valid/)).toBeTruthy());
    const counts = document.querySelector(".setup-counts").textContent;
    expect(counts).toMatch(/2Categories/);
    expect(counts).toMatch(/3Products/);
    expect(counts).toMatch(/15Survey Questions/);
    expect(counts).toMatch(/4Survey Plans/);
    expect(screen.getByText(/1 existing category is reused/)).toBeTruthy();
    expect(importSetupFile).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Save & Next" }));
    await waitFor(() => expect(screen.getByText(/Import Complete/)).toBeTruthy());
    expect(importSetupFile).toHaveBeenCalledWith(xlsx);
    expect(onImported).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Peanuts launch" })).toBeTruthy();
    expect(screen.getByText("Ready to Kick Off")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Import" }));
    expect(onImported).toHaveBeenCalledWith(summary);
  });

  it("a failed import shows the server's problems (nothing saved)", async () => {
    checkSetupFile.mockResolvedValue({ ok: true, errors: [], summary });
    importSetupFile.mockRejectedValue({ response: { data: { detail: { code: "import_invalid", message: "Nothing was saved",
      errors: [{ sheet: "Projects", row: 3, column: null, message: "Add 5-10 survey questions." }] } } } });
    render(<SetupImportDialog onClose={() => {}} />);
    pick();
    fireEvent.click(screen.getByRole("button", { name: "Check File" }));
    await waitFor(() => screen.getByRole("button", { name: "Save & Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Save & Next" }));
    await waitFor(() => expect(screen.getByText("Add 5-10 survey questions.")).toBeTruthy());
    expect(screen.getByText("1 Problem Found.")).toBeTruthy();
  });
});
