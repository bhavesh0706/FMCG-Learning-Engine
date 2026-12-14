import { useEffect, useState } from "react";
import { getSession, onSessionChange } from "./auth";

/*
  Phase 2: which pages (menus) and actions iAppsControl allows the signed-in person.

  The server sends them with sign-in and /auth/me ("permissions"):
    mode                 off | report | enforce   (missing = iAppsControl isn't used)
    known                false when iAppsControl couldn't be asked: everything stays visible
    menus / actions      what this person's FMCG role holds (MENU_NAME / PERMISSION_CODE)
    controlled_menus     what iAppsControl controls; anything else isn't restricted by it
    controlled_actions
    full                 true: the person's pages are exactly the menus iAppsControl gives them
                         (staff, enforce): a page can be given to one employee, whatever their role
    nav                  their menus and the groups above them, from Menu Management (label, order,
                         icon, parent): the sidebar is drawn from it, like HRMS

  Only "enforce" hides anything. The server checks every request itself as well, so a
  hidden button is a convenience, not the protection.
*/

// Page of the Admin / Survey person app -> its menu in iAppsControl
export const PAGE_MENU = {
  home: "FMCG_ADMIN_HOME",
  history: "FMCG_ADMIN_HISTORY",
  projects: "FMCG_ADMIN_PROJECTS",
  catalog: "FMCG_ADMIN_CATALOG",
  team: "FMCG_ADMIN_TEAM",
  masters: "FMCG_ADMIN_MASTERS",
  survey: "FMCG_SURVEY_TAKE",
  analyze: "FMCG_SURVEY_RECORD",
  mine: "FMCG_SURVEY_MINE",
};

// Super Admin portal sections and product tabs -> their menus
export const ORG_MENU = {
  overview: "FMCG_SA_OVERVIEW",
  catalog: "FMCG_SA_CATALOG",
  products: "FMCG_SA_PRODUCTS",
  projects: "FMCG_SA_PROJECTS",
  recipes: "FMCG_SA_RECIPES",
  surveys: "FMCG_SA_SURVEYS",
  analytics: "FMCG_SA_ANALYTICS",
  updates: "FMCG_SA_UPDATES",
  masters: "FMCG_SA_MASTERS",
  templates: "FMCG_SA_QTEMPLATES",
  account: "FMCG_SA_ACCOUNT",
};
export const PRODUCT_TAB_MENU = {
  standards: "FMCG_SA_PROD_STANDARDS",
  recipe: "FMCG_SA_PROD_RECIPE",
  report: "FMCG_SA_PROD_REPORT",
  rounds: "FMCG_SA_PROD_ROUNDS",
  recording: "FMCG_SA_PROD_RECORDING",
  compare: "FMCG_SA_PROD_COMPARE",
};

// Every page of the Admin / Survey person app, in the built-in order
export const STAFF_PAGES = ["survey", "analyze", "mine", "home", "history", "projects", "catalog", "team", "masters"];
const MENU_PAGE = Object.fromEntries(Object.entries(PAGE_MENU).map(([page, menu]) => [menu, page]));

const enforced = (p) => Boolean(p && p.mode === "enforce" && p.known);

/** True when iAppsControl decides this person's pages completely (see "full" above). */
export const isFull = (p = permissionsOf()) => Boolean(enforced(p) && p.full);

/**
 * The staff pages this person may open: exactly the menus iAppsControl gives them (full), or their
 * role's pages narrowed by it. Record feedback is step 4 of a survey, so it also needs Take survey.
 */
export function staffPages(rolePages, p = permissionsOf()) {
  const list = isFull(p)
    ? STAFF_PAGES.filter((page) => (p.menus || []).includes(PAGE_MENU[page]))
    : rolePages.filter((page) => canOpen(PAGE_MENU[page], p));
  return list.filter((page) => page !== "analyze" || list.includes("survey"));
}

// Icon names typed in iAppsControl's Menu Management -> the app's icons (components/NavIcon.jsx).
// An icon name the app doesn't have falls back to the page's own icon.
export const MENU_ICONS = {
  home: "home", "house": "home", "layout-dashboard": "overview", "clipboard-check": "survey",
  "clipboard-list": "survey", clipboard: "survey", mic: "survey", "list-checks": "mine", list: "mine",
  history: "history", clock: "history", "folder-kanban": "projects", folder: "projects", layers: "catalog",
  tag: "catalog", tags: "catalog", users: "team", "user-cog": "team", user: "team", database: "masters",
  settings: "masters", package: "products", "chef-hat": "recipes", "bar-chart-3": "analytics",
  "bar-chart": "analytics", bell: "updates", "building-2": "overview",
};

/**
 * The sidebar as Menu Management describes it: groups (header menus, by their order) with the
 * person's pages (labels, order, icons from iAppsControl). Pages without a group go under "Pages".
 * null when iAppsControl doesn't decide the pages (the built-in sidebar is used).
 */
export function menuNav(pages, p = permissionsOf()) {
  if (!isFull(p) || !Array.isArray(p.nav) || !p.nav.length) return null;
  const byMenu = Object.fromEntries(p.nav.map((n) => [n.menu, n]));
  const groups = new Map();
  for (const page of pages) {
    const n = byMenu[PAGE_MENU[page]];
    const head = n && n.parent ? byMenu[n.parent] : null;
    const key = head ? head.menu : "";
    if (!groups.has(key)) groups.set(key, { label: head ? head.label : "Pages", order: head ? head.order : 1e6, items: [] });
    groups.get(key).items.push({ page, label: n ? n.label : null, order: n ? n.order : 1e6, icon: n ? MENU_ICONS[n.icon] || null : null });
  }
  return [...groups.values()]
    .sort((a, b) => a.order - b.order)
    .map((g) => ({ ...g, items: g.items.sort((a, b) => a.order - b.order) }));
}

/** A page's label from Menu Management (Display Text), when iAppsControl decides the pages. */
export function menuLabel(page, p = permissionsOf()) {
  if (!isFull(p)) return null;
  const n = (p.nav || []).find((x) => x.menu === PAGE_MENU[page]);
  return n ? n.label : null;
}

export { MENU_PAGE };

// The page the person is on (sent with every request): services/currentPage.js
export { setCurrentMenu, getCurrentMenu } from "./currentPage";

export function permissionsOf(session = getSession()) {
  return session?.permissions || null;
}

/** May this person open the page with this iAppsControl menu name? */
export function canOpen(menu, p = permissionsOf()) {
  if (!menu || !enforced(p)) return true;
  if (!(p.controlled_menus || []).includes(menu)) return true;
  return (p.menus || []).includes(menu);
}

/** May this person use the action with this iAppsControl permission code? */
export function canDo(code, p = permissionsOf()) {
  if (!code || !enforced(p)) return true;
  if (!(p.controlled_actions || []).includes(code)) return true;
  return (p.actions || []).includes(code);
}

/** The current permissions, re-rendering when they change (sign-in, refresh, sign-out). */
export function usePermissions() {
  const [p, setP] = useState(() => permissionsOf());
  useEffect(() => onSessionChange((s) => setP(permissionsOf(s))), []);
  return p;
}

/** { can(code), canOpen(menu) } bound to the current permissions, for components. */
export function useCan() {
  const p = usePermissions();
  return { can: (code) => canDo(code, p), canOpen: (menu) => canOpen(menu, p), permissions: p };
}
