import { goBack, homePath, parentPath, useCurrentPath, useNavDepth } from "../services/navHistory";

/*
  The page's Back button: the first thing in the breadcrumb row of every inner page
  ("‹ Back │ Home › Products › Recipe"), next to where you are, without its own row.
  It goes to the page you were on before this one (the same as the browser's Back). On a page
  opened directly (a link, a bookmark, a refresh) there is no earlier app page, so it goes up to
  the page's section, then Home. On Home with nothing before it, it isn't shown.

  Breadcrumb.jsx renders it; on its own: <BackButton /> (home = the portal's start page).
*/
export default function BackButton({ home = homePath() }) {
  const depth = useNavDepth();
  const path = useCurrentPath();
  if (depth === 0 && !parentPath(path, home)) return null;
  return (
    <button type="button" className="page-back" onClick={() => goBack({ home })}
      aria-label={depth > 0 ? "Back to the previous page" : "Back"} title="Back to the previous page">
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
        <path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="page-back-label">Back</span>
    </button>
  );
}

