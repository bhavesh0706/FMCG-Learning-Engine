import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Sidebar from "./Sidebar";

const groups = [{ label: "Workspace", items: [{ key: "overview", label: "Overview", icon: "overview", active: true, onClick: () => {} }] }];
const brand = { mark: "A", name: "Acme Foods", sub: "ShelfVoice" };

describe("Sidebar", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("opens over the page while the mouse is on the collapsed sidebar, and closes when it leaves", () => {
    render(<Sidebar brand={brand} groups={groups} collapsed onToggle={() => {}} />);
    const aside = screen.getByLabelText("Main navigation");
    expect(aside.className).toContain("is-collapsed");

    fireEvent.mouseEnter(aside);
    act(() => vi.advanceTimersByTime(60));
    expect(aside.className).toContain("is-collapsed"); // a cursor only passing by doesn't open it
    act(() => vi.advanceTimersByTime(100));
    expect(aside.className).toContain("is-peek");
    expect(aside.className).not.toContain("is-collapsed");

    fireEvent.mouseLeave(aside);
    act(() => vi.advanceTimersByTime(250));
    expect(aside.className).toContain("is-collapsed");
    expect(aside.className).not.toContain("is-peek");
  });

  it("stays as it is on hover when it is kept open, and the logo keeps it open or collapsed", () => {
    const onToggle = vi.fn();
    render(<Sidebar brand={brand} groups={groups} collapsed={false} onToggle={onToggle} />);
    const aside = screen.getByLabelText("Main navigation");
    fireEvent.mouseEnter(aside);
    act(() => vi.advanceTimersByTime(300));
    expect(aside.className).not.toContain("is-peek");
    fireEvent.click(screen.getByLabelText("Collapse the sidebar"));
    expect(onToggle).toHaveBeenCalledTimes(1);
  });
});
