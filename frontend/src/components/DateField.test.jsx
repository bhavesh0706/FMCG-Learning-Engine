import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import DateField from "./DateField";

// The calendar works from the keyboard: arrows move the day, Enter chooses it.
describe("DateField keyboard", () => {
  const open = (props) => {
    const onChange = vi.fn();
    render(<DateField value="2026-12-16" onChange={onChange} ariaLabel="Start date" {...props} />);
    fireEvent.click(screen.getByRole("button", { name: /Start date/ }));
    return onChange;
  };

  it("focuses the chosen day when it opens, and arrows move it", () => {
    const onChange = open();
    const grid = screen.getByRole("grid");
    expect(document.activeElement?.dataset.iso).toBe("2026-12-16");
    fireEvent.keyDown(grid, { key: "ArrowRight" });
    expect(document.activeElement?.dataset.iso).toBe("2026-12-17");
    fireEvent.keyDown(grid, { key: "ArrowDown" });
    expect(document.activeElement?.dataset.iso).toBe("2026-12-24");
    fireEvent.keyDown(grid, { key: "ArrowUp" });
    fireEvent.keyDown(grid, { key: "ArrowLeft" });
    expect(document.activeElement?.dataset.iso).toBe("2026-12-16");
    fireEvent.click(document.activeElement);
    expect(onChange).toHaveBeenCalledWith("2026-12-16");
  });

  it("moves into the next month and never before the earliest allowed day", () => {
    open({ min: "2026-12-14" });
    const grid = screen.getByRole("grid");
    fireEvent.keyDown(grid, { key: "PageDown" });
    expect(document.activeElement?.dataset.iso).toBe("2027-01-16");
    fireEvent.keyDown(grid, { key: "PageUp" });
    fireEvent.keyDown(grid, { key: "ArrowUp" });
    expect(document.activeElement?.dataset.iso).toBe("2026-12-14");
  });
});
