import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import BackButton from "../components/BackButton";
import Breadcrumb from "../components/Breadcrumb";
import {
  canGoBack, currentPath, goBack, idAfter, navDepth, navigate, parentPath, replacePath, resetNavHistory, setHomePath, startNavHistory,
} from "./navHistory";

// Each test starts on a fresh app address: a new tab opened directly at `path` (depth 0).
const openDirectly = (path) => {
  setHomePath("overview"); // the Super Admin portal's start page
  resetNavHistory();
  window.history.replaceState(null, "", `#/${path}`);
  startNavHistory();
};
const go = async (path) => {
  navigate(path);
  await waitFor(() => expect(currentPath()).toBe(path));
};
const back = async (expected) => {
  window.history.back();
  await waitFor(() => expect(currentPath()).toBe(expected));
};

describe("the app's navigation history", () => {
  beforeEach(() => openDirectly("overview"));
  afterEach(() => resetNavHistory());

  it("a page opened directly has no previous app page; each page opened in the app is one deeper", async () => {
    expect(navDepth()).toBe(0);
    expect(canGoBack()).toBe(false);
    await go("projects");
    expect(navDepth()).toBe(1);
    await go("projects/12");
    expect(navDepth()).toBe(2);
    expect(canGoBack()).toBe(true);
  });

  it("Back goes to the ACTUAL previous page (not a fixed page), through nested pages and tabs", async () => {
    await go("products");
    await go("products/7/recipe");
    await go("products/7/report");
    await go("projects/12");
    expect(goBack({ home: "overview" })).toBe("history");
    await waitFor(() => expect(currentPath()).toBe("products/7/report"));
    goBack({ home: "overview" });
    await waitFor(() => expect(currentPath()).toBe("products/7/recipe")); // the tab before
    goBack({ home: "overview" });
    await waitFor(() => expect(currentPath()).toBe("products"));
    expect(navDepth()).toBe(1);
  });

  it("browser Back and Forward keep the depth right (the app's Back follows the browser's)", async () => {
    await go("catalog");
    await go("catalog/product/5");
    await back("catalog");
    expect(navDepth()).toBe(1);
    window.history.forward();
    await waitFor(() => expect(currentPath()).toBe("catalog/product/5"));
    expect(navDepth()).toBe(2);
    await back("catalog");
    await back("overview");
    expect(navDepth()).toBe(0);
  });

  it("a refresh keeps the depth (it is stored with the history entry)", async () => {
    await go("projects");
    await go("projects/3");
    resetNavHistory(); // the page reloads: scripts start again, history.state survives
    startNavHistory();
    expect(navDepth()).toBe(2);
  });

  it("opened directly (no earlier app page): Back goes up to the page's parent, replacing the entry (no loop)", async () => {
    openDirectly("products/7/recipe");
    const before = window.history.length;
    expect(goBack({ home: "overview" })).toBe("parent");
    expect(currentPath()).toBe("products/7");
    expect(window.history.length).toBe(before); // replaced, not added: Back can't bounce back to the child
    goBack({ home: "overview" });
    expect(currentPath()).toBe("products");
    goBack({ home: "overview" });
    expect(currentPath()).toBe("overview");
    expect(goBack({ home: "overview" })).toBe("none"); // Home with nothing before it: stays
    expect(currentPath()).toBe("overview");
  });

  it("redirects replace the address: no duplicate entries and the depth stays", async () => {
    await go("projects");
    const before = window.history.length;
    let changed = 0;
    const count = () => { changed += 1; };
    window.addEventListener("hashchange", count);
    replacePath("projects/9");
    window.removeEventListener("hashchange", count);
    expect(window.history.length).toBe(before);
    expect(navDepth()).toBe(1);
    expect(changed).toBe(1); // the pages still hear about it
    navigate("projects/9"); // the page already open: no new entry
    expect(window.history.length).toBe(before);
  });

  it("parent pages: one level up, skipping connector words, then the section, then Home", () => {
    expect(parentPath("products/12/recipe", "overview")).toBe("products/12");
    expect(parentPath("catalog/product/12", "home")).toBe("catalog");
    expect(parentPath("catalog/product/12/recipe", "home")).toBe("catalog/product/12");
    expect(parentPath("survey-history/product/5/round/2", "home")).toBe("survey-history/product/5");
    expect(parentPath("survey-history/feedback/9", "home")).toBe("survey-history");
    expect(parentPath("projects/new/4/1", "overview")).toBe("projects/new/4");
    expect(parentPath("team", "home")).toBe("home");
    expect(parentPath("home", "home")).toBeNull();
    expect(parentPath("", "home")).toBe("home");
  });

  it("reads ids from the address", () => {
    expect(idAfter("projects", "projects/12")).toBe(12);
    expect(idAfter("projects", "projects")).toBeNull();
    expect(idAfter("catalog/product", "catalog/product/5/recipe")).toBe(5);
    expect(idAfter("my-surveys", "my-surveys/x")).toBeNull();
  });
});

describe("the page Back button", () => {
  afterEach(() => resetNavHistory());

  it("is hidden on Home when there is nothing to go back to", () => {
    openDirectly("overview");
    render(<BackButton home="overview" />);
    expect(screen.queryByRole("button", { name: /back/i })).toBeNull();
  });

  it("appears after navigating and takes you to the previous page", async () => {
    openDirectly("overview");
    render(<BackButton home="overview" />);
    await act(async () => { await go("updates"); });
    await act(async () => { await go("products/4"); });
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous page" }));
    await waitFor(() => expect(currentPath()).toBe("updates"));
  });

  it("on a page opened directly it is still there and goes to the parent page", async () => {
    openDirectly("projects/12");
    render(<BackButton home="overview" />);
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(currentPath()).toBe("projects"));
  });
});

describe("the Back button in the breadcrumb row", () => {
  afterEach(() => resetNavHistory());

  it("leads the breadcrumb: Back, a divider, then Home › … (no extra row)", async () => {
    openDirectly("overview");
    render(<Breadcrumb items={[{ label: "Products" }]} />);
    await act(async () => { await go("products"); });
    const row = screen.getByRole("navigation", { name: "Breadcrumb" });
    const first = row.firstElementChild;
    expect(first.tagName).toBe("BUTTON");
    expect(first.className).toBe("page-back");
    expect(first.nextElementSibling.className).toBe("breadcrumb-divider");
    expect(row.textContent).toBe("BackHome›Products");
    fireEvent.click(first);
    await waitFor(() => expect(currentPath()).toBe("overview"));
  });

  it("is left out where there is nothing to go back to (and with back={false})", () => {
    openDirectly("overview");
    const { unmount } = render(<Breadcrumb items={[{ label: "Overview" }]} />);
    expect(screen.queryByRole("button", { name: /back/i })).toBeNull();
    expect(document.querySelector(".breadcrumb-divider")).toBeNull();
    unmount();
    openDirectly("products/3");
    render(<Breadcrumb items={[{ label: "Products" }]} back={false} />);
    expect(screen.queryByRole("button", { name: /back/i })).toBeNull();
  });
});
