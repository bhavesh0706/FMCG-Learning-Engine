import { useEffect, useState } from "react";

/* The sidebar's state (components/Sidebar.jsx): whether the screen is wide enough for it,
   and whether it is collapsed (remembered in this browser). */

const STORE = "fmcg.sidebarCollapsed";
const WIDE = "(min-width: 761px)"; // the phone layer starts at 760px (responsive.css)

/** True on screens wide enough for the sidebar. */
export function useWideScreen() {
  const [wide, setWide] = useState(() => typeof window === "undefined" || window.matchMedia?.(WIDE).matches !== false);
  useEffect(() => {
    const mq = window.matchMedia?.(WIDE);
    if (!mq) return undefined;
    const on = () => setWide(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return wide;
}

/** The sidebar's collapsed state, remembered in this browser. */
export function useSidebarCollapsed() {
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(STORE) === "1";
    } catch {
      return false;
    }
  });
  const toggle = () => setCollapsed((c) => {
    try {
      localStorage.setItem(STORE, c ? "0" : "1");
    } catch {
      // storage blocked: the choice lasts until the page reloads
    }
    return !c;
  });
  return [collapsed, toggle];
}
