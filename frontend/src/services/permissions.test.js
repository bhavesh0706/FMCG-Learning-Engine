import { describe, expect, it } from "vitest";
import { canDo, canOpen, menuLabel, menuNav, staffPages } from "./permissions";

const enforce = {
  mode: "enforce",
  known: true,
  menus: ["FMCG_ADMIN_TEAM"],
  actions: ["fmcg.team.view"],
  controlled_menus: ["FMCG_ADMIN_TEAM", "FMCG_ADMIN_MASTERS"],
  controlled_actions: ["fmcg.team.view", "fmcg.team.delete"],
};

describe("iAppsControl permissions on the web", () => {
  it("allows everything when iAppsControl isn't used", () => {
    expect(canOpen("FMCG_ADMIN_MASTERS", null)).toBe(true);
    expect(canDo("fmcg.team.delete", null)).toBe(true);
  });

  it("hides nothing in report mode or when iAppsControl couldn't answer", () => {
    expect(canDo("fmcg.team.delete", { ...enforce, mode: "report" })).toBe(true);
    expect(canDo("fmcg.team.delete", { ...enforce, known: false })).toBe(true);
  });

  it("follows the role when enforcing", () => {
    expect(canOpen("FMCG_ADMIN_TEAM", enforce)).toBe(true);
    expect(canOpen("FMCG_ADMIN_MASTERS", enforce)).toBe(false);
    expect(canDo("fmcg.team.view", enforce)).toBe(true);
    expect(canDo("fmcg.team.delete", enforce)).toBe(false);
  });

  it("doesn't restrict pages or actions iAppsControl doesn't control", () => {
    expect(canOpen("FMCG_ADMIN_HOME", enforce)).toBe(true);
    expect(canDo("fmcg.team.sign_out", enforce)).toBe(true);
  });

  it("gives one employee exactly the pages iAppsControl gives them, whatever their role", () => {
    // A survey person given only Team (and not their usual survey pages)
    const full = { ...enforce, full: true, menus: ["FMCG_ADMIN_TEAM"] };
    expect(staffPages(["survey", "analyze", "mine"], full)).toEqual(["team"]);
    // Without "full" (report mode, or iAppsControl not deciding), the role's pages stay
    expect(staffPages(["survey", "analyze", "mine"], { ...enforce, mode: "report", full: false })).toEqual(["survey", "analyze", "mine"]);
  });

  it("needs Take survey for Record feedback (its step 4)", () => {
    const full = { ...enforce, full: true, menus: ["FMCG_SURVEY_RECORD", "FMCG_SURVEY_MINE"] };
    expect(staffPages(["survey", "analyze", "mine"], full)).toEqual(["mine"]);
  });

  it("draws the sidebar from Menu Management: groups, labels, order, icons", () => {
    const full = {
      ...enforce, full: true, menus: ["FMCG_ADMIN_TEAM", "FMCG_SURVEY_MINE"],
      nav: [
        { menu: "FMCG_SURVEY_MINE", label: "My work", order: 3, icon: "list-checks", type: "link", parent: "FMCG_SURVEY" },
        { menu: "FMCG_ADMIN_TEAM", label: "People", order: 5, icon: "no-such-icon", type: "link", parent: "FMCG_ADMIN" },
        { menu: "FMCG_ADMIN", label: "Admin Portal", order: 10, icon: null, type: "header", parent: null },
        { menu: "FMCG_SURVEY", label: "Survey", order: 20, icon: null, type: "header", parent: null },
      ],
    };
    expect(menuNav(["mine", "team"], full)).toEqual([
      { label: "Admin Portal", order: 10, items: [{ page: "team", label: "People", order: 5, icon: null }] },
      { label: "Survey", order: 20, items: [{ page: "mine", label: "My work", order: 3, icon: "mine" }] },
    ]);
    expect(menuLabel("team", full)).toBe("People");
    expect(menuNav(["mine"], { ...full, full: false })).toBeNull(); // built-in sidebar
  });
});
