/*
  Header icon for every popup (Modal.jsx). The icon and its colour follow what the popup
  is about: picked from the title, or set with <Modal icon="...">.
*/
const ICONS = {
  product: { tone: "brand", d: "M3.5 7.5 12 3l8.5 4.5v9L12 21l-8.5-4.5zM3.5 7.5 12 12l8.5-4.5M12 12v9M7.8 5.3l8.4 4.5" },
  category: { tone: "act", d: "M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18" },
  ingredient: { tone: "pos", d: "M5 19c0-8 5-13 14-14-1 9-6 14-14 14zM5 19l7-7" },
  recipe: { tone: "pos", d: "M9 3h6M10 3v6.5L4.8 18.4A1.7 1.7 0 0 0 6.3 21h11.4a1.7 1.7 0 0 0 1.5-2.6L14 9.5V3M7.5 15h9" },
  questions: { tone: "violet", d: "M10 6h10M10 12h10M10 18h10M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2" },
  person: { tone: "teal", d: "M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM3 21v-1a6 6 0 0 1 9.5-4.9M18 14v6M15 17h6" },
  team: { tone: "teal", d: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-1a6 6 0 0 1 12 0v1M16 3.5a4 4 0 0 1 0 7M22 21v-1a6 6 0 0 0-4-5.6" },
  admin: { tone: "brand", d: "M12 3l7.5 3v5.5c0 4.5-3.2 8.3-7.5 9.5-4.3-1.2-7.5-5-7.5-9.5V6zM9 12l2 2 4-4" },
  key: { tone: "act", d: "M14.5 9.5a4.5 4.5 0 1 1-9 0 4.5 4.5 0 0 1 9 0zM13 12.5l7.5 7.5M17 16.5l2-2M19 18.5l1.5-1.5" },
  edit: { tone: "brand", d: "M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16zM13.5 6.5l4 4" },
  approve: { tone: "pos", d: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM8 12.5l2.7 2.7L16.5 9.5" },
  delete: { tone: "neg", d: "M4 7h16M9 7V5h6v2M6.5 7l1 13h9l1-13M10 11v5M14 11v5" },
  report: { tone: "teal", d: "M3 4h18M4 4v11h16V4M12 15v3M8 21l4-3 4 3M8 11V9M12 11V7M16 11v-3" },
  project: { tone: "brand", d: "M9 4h6v3H9zM7 5.5H5.5A1.5 1.5 0 0 0 4 7v12.5A1.5 1.5 0 0 0 5.5 21h13a1.5 1.5 0 0 0 1.5-1.5V7a1.5 1.5 0 0 0-1.5-1.5H17M8 12h8M8 16h5" },
  launch: { tone: "pos", d: "M5 15c-1 1-1.5 4-1.5 4.5S6 19 9 18M14 4c3-1 5.5-.5 6 0s1 3 0 6l-6 6-6-6zM15 9h.01M9 16l-3-3" },
  target: { tone: "teal", d: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2z" },
  // a spreadsheet: Import From Excel
  excel: { tone: "pos", d: "M4 4h16v16H4zM4 9h16M4 14h16M10 9v11M15 9v11" },
  master: { tone: "neutral", d: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" },
  general: { tone: "brand", d: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z" },
};

// First match wins: more specific words before general ones ("Delete … category" is a delete).
const RULES = [
  [/delete|remove|reject/, "delete"],
  [/password/, "key"],
  [/kick off|launch|start survey/, "launch"],
  [/ingredient/, "ingredient"],
  [/question|template/, "questions"],
  [/recipe/, "recipe"],
  [/categor/, "category"],
  [/product/, "product"],
  [/super admin|\badmin\b/, "admin"],
  [/team|member/, "team"],
  [/powerpoint|report|slides/, "report"],
  [/target|response/, "target"],
  [/master|table|value|list/, "master"],
  [/project|plan/, "project"],
  [/^edit\b/, "edit"],
];

export function modalIconFor(title) {
  const t = String(title || "").toLowerCase();
  const hit = RULES.find(([re]) => re.test(t));
  return hit ? hit[1] : "general";
}

export default function ModalIcon({ name }) {
  const icon = ICONS[name] || ICONS.general;
  return (
    <span className={`modal-icon tone-${icon.tone}`} aria-hidden="true">
      <svg viewBox="0 0 24 24" width="22" height="22" focusable="false" fill="none" stroke="currentColor"
        strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d={icon.d} />
      </svg>
    </span>
  );
}
