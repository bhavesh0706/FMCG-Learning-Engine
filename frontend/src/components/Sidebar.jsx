import { useEffect, useRef, useState } from "react";
import NavIcon from "./NavIcon";

/*
  Main navigation as a left sidebar (desktop; phones keep the top bar with its bottom tab bar,
  see responsive.css). Used by the Admin / Survey person app (App.jsx) and the Super Admin
  portal (OrgPortal.jsx).

    Open       logo and name, section headings, icon + label for every page.
    (Notifications and the account menu stay in the top header, like the HRMS layout.)
    Collapsed  icons only. Moving the mouse onto it opens it over the page (the page doesn't
               move); moving back to the page closes it. A short delay on both sides stops it
               flickering when the cursor only passes by. Keyboard focus shows an icon's name.
  Clicking the logo keeps it open / collapsed; the choice is remembered in this browser
  (services/sidebarState.js).
*/

const OPEN_DELAY = 120; // ms on the sidebar before it opens
const CLOSE_DELAY = 200; // ms off the sidebar before it closes

/*
  groups: [{ label, items: [{ key, label, icon, active, onClick, count }] }]
  brand:  { mark, name, sub }  (the logo button keeps the sidebar open or collapsed)
*/
export default function Sidebar({ brand, groups, collapsed, onToggle }) {
  const [peek, setPeek] = useState(false); // collapsed, but opened by the mouse for now
  const [tip, setTip] = useState(null); // { text, top } for keyboard focus on a collapsed icon
  const timer = useRef(null);
  const canHover = typeof window !== "undefined" && window.matchMedia?.("(hover: hover)").matches !== false;
  const looksCollapsed = collapsed && !peek;

  useEffect(() => () => clearTimeout(timer.current), []);

  const onEnter = () => {
    if (!collapsed || !canHover) return;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { setTip(null); setPeek(true); }, OPEN_DELAY);
  };
  const onLeave = () => {
    clearTimeout(timer.current);
    if (peek) timer.current = setTimeout(() => setPeek(false), CLOSE_DELAY);
  };

  const showTip = (text) => (e) => {
    if (!looksCollapsed) return;
    const r = e.currentTarget.getBoundingClientRect();
    setTip({ text, top: r.top + r.height / 2 });
  };
  const hideTip = () => setTip(null);

  const toggle = () => {
    clearTimeout(timer.current);
    setTip(null);
    setPeek(false);
    onToggle();
  };

  return (
    <aside className={`sidebar${looksCollapsed ? " is-collapsed" : ""}${collapsed && peek ? " is-peek" : ""}`}
      aria-label="Main navigation" onMouseEnter={onEnter} onMouseLeave={onLeave}>
      <div className="sb-top">
        {/* The logo keeps the sidebar open, or collapsed to icons */}
        <button type="button" className="sb-brand" onClick={toggle} aria-expanded={!collapsed}
          aria-label={collapsed ? "Keep the sidebar open" : "Collapse the sidebar"}
          title={collapsed ? (peek ? "Keep open" : undefined) : "Collapse"}
          onFocus={showTip("Open the sidebar")} onBlur={hideTip}>
          <span className="sb-mark" aria-hidden="true">{brand.mark}</span>
          <span className="sb-brand-text">
            <strong>{brand.name}</strong>
            {brand.sub && <small>{brand.sub}</small>}
          </span>
        </button>
      </div>

      <nav className="sb-nav" aria-label="Main">
        {groups.filter((g) => g.items.length).map((g) => (
          <div className="sb-group" key={g.label}>
            <div className="sb-sec" aria-hidden={looksCollapsed || undefined}>{g.label}</div>
            {g.items.map((it) => (
              <button key={it.key} type="button" className={`sb-item${it.active ? " is-active" : ""}${it.primary ? " is-primary" : ""}`}
                aria-current={it.active ? "page" : undefined} aria-label={looksCollapsed ? it.label : undefined}
                onClick={() => { it.onClick(); if (peek) { clearTimeout(timer.current); setPeek(false); } }}
                onFocus={showTip(it.label)} onBlur={hideTip}>
                <NavIcon name={it.icon} />
                <span className="sb-label">{it.label}</span>
                {it.count > 0 && <span className="sb-count" aria-label={`${it.count} new`}>{it.count > 99 ? "99+" : it.count}</span>}
              </button>
            ))}
          </div>
        ))}
      </nav>

      {tip && looksCollapsed && (
        <div className="sb-tip" role="tooltip" style={{ top: tip.top }}>{tip.text}</div>
      )}
    </aside>
  );
}
