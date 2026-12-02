import { useEffect, useState } from "react";

/*
  In-app navigation history, shared by the Admin / Survey person app (App.jsx) and the Super Admin
  portal (OrgPortal.jsx). Every page, inner page and tab lives in the address (#/catalog/product/12),
  so the browser's own history IS the app's history: browser Back / Forward, refresh and bookmarks all
  work, and the app's Back button simply steps back through the same entries.

  Each history entry is tagged with its depth in this tab's app history (history.state.fmcgDepth):
    0   the first app page of this tab (opened from a link, a bookmark, a typed address or a refresh of it)
    n   the n-th page reached inside the app after that
  Back goes to the real previous page (history.back()) while the depth is above 0. At depth 0 there is
  no previous app page (a page opened directly), so Back goes to the page's parent instead (its section,
  then Home), replacing the entry, so Back never leaves the app and never loops between two pages.

  Redirects (an empty or forbidden address) REPLACE the entry, so they never add an entry Back would
  land on and be redirected from again.
*/

const KEY = "fmcgDepth";
let depth = 0;
let started = false;
const listeners = new Set();

const stateOf = () => (window.history.state && typeof window.history.state === "object" ? window.history.state : {});
const notify = () => listeners.forEach((fn) => fn(depth));

/** Tag the current entry: a new one (no tag yet) is one deeper than the page we came from. */
function sync() {
  const s = stateOf();
  if (typeof s[KEY] === "number") {
    depth = s[KEY];
  } else {
    depth += 1;
    window.history.replaceState({ ...s, [KEY]: depth }, "");
  }
  notify();
}

/** Starts tracking (once per page load). The current entry keeps its depth after a refresh. */
export function startNavHistory() {
  if (started) return;
  started = true;
  const s = stateOf();
  depth = typeof s[KEY] === "number" ? s[KEY] : 0;
  if (typeof s[KEY] !== "number") window.history.replaceState({ ...s, [KEY]: depth }, "");
  // A changed address adds an entry (popstate and hashchange may both fire: sync is idempotent).
  window.addEventListener("popstate", sync);
  window.addEventListener("hashchange", sync);
}

/** For tests: forget the tracking so it can start again. */
export function resetNavHistory() {
  window.removeEventListener("popstate", sync);
  window.removeEventListener("hashchange", sync);
  started = false;
  depth = 0;
  listeners.clear();
}

// The app's start page ("overview" for the Super Admin, "home" / "take-survey" for the others): where
// Back ends up when there is nothing before a page. Set by each portal (setHomePath).
let homeSlug = "home";
export const setHomePath = (path) => { homeSlug = path || "home"; };
export const homePath = () => homeSlug;

export const navDepth = () => depth;
export const canGoBack = () => depth > 0;

/** The current path without "#/": "catalog/product/12". */
export const currentPath = () => (window.location.hash || "").replace(/^#\/?/, "").split("?")[0].replace(/\/+$/, "");

/** Opens an app page: a new history entry (nothing happens for the page already open). */
export function navigate(path) {
  const want = `#/${String(path || "").replace(/^#?\/?/, "")}`;
  if (window.location.hash !== want) window.location.hash = want;
}

/** Shows another address in place of the current entry (redirects, normalising an address). */
export function replacePath(path) {
  const want = `#/${String(path || "").replace(/^#?\/?/, "")}`;
  if (window.location.hash === want) return;
  window.history.replaceState({ ...stateOf(), [KEY]: depth }, "", want);
  // replaceState fires no event: let the pages that follow the address know.
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

// Words that only connect a section to an id ("catalog/product/12", "survey-history/round/2"):
// a parent never ends with one.
const CONNECTORS = new Set(["product", "feedback", "round", "new", "plan"]);

/**
 * The parent of a path: one level up, skipping connector words, then the section, then Home.
 * "products/12/recipe" -> "products/12" -> "products" -> home; "catalog/product/12" -> "catalog".
 */
export function parentPath(path, home) {
  const parts = String(path || "").split("/").filter(Boolean);
  if (parts.length <= 1) return parts[0] === home ? null : home;
  parts.pop();
  while (parts.length > 1 && CONNECTORS.has(parts[parts.length - 1])) parts.pop();
  return parts.join("/") || home;
}

/**
 * Back: the real previous app page when there is one, otherwise the parent of this page (or `fallback`).
 * Returns what it did: "history", "parent" or "none" (already at Home with nothing before it).
 */
export function goBack({ home = homeSlug, fallback = null } = {}) {
  if (canGoBack()) {
    window.history.back();
    return "history";
  }
  const target = fallback ?? parentPath(currentPath(), home);
  if (!target || target === currentPath()) return "none";
  replacePath(target);
  return "parent";
}

/** React: the current depth, updated on every navigation. */
export function useNavDepth() {
  const [value, setValue] = useState(depth);
  useEffect(() => {
    const fn = (d) => setValue(d);
    listeners.add(fn);
    setValue(depth);
    return () => listeners.delete(fn);
  }, []);
  return value;
}

/** React: the current path, updated on every navigation. */
export function useCurrentPath() {
  const [path, setPath] = useState(currentPath);
  useEffect(() => {
    const fn = () => setPath(currentPath());
    window.addEventListener("hashchange", fn);
    window.addEventListener("popstate", fn);
    return () => {
      window.removeEventListener("hashchange", fn);
      window.removeEventListener("popstate", fn);
    };
  }, []);
  return path;
}

/** The id an address carries after `prefix` ("my-surveys" + "#/my-surveys/12" -> 12), else null. */
export function idAfter(prefix, path = currentPath()) {
  const rest = path.startsWith(`${prefix}/`) ? path.slice(prefix.length + 1).split("/") : [];
  return /^\d+$/.test(rest[0] || "") ? Number(rest[0]) : null;
}

/** React: idAfter(prefix), following the address (Back / Forward / links all update it). */
export function useRouteId(prefix) {
  const path = useCurrentPath();
  return idAfter(prefix, path);
}

/** React: true when the page Back button shows (there is an earlier page, or a parent to go up to). */
export function useShowsBack(home = homeSlug) {
  const depth = useNavDepth();
  const path = useCurrentPath();
  return depth > 0 || Boolean(parentPath(path, home));
}
