import { useState } from "react";

/*
  Whether an account has been copied to iAppsControl (the central user / role manager).
  Shown on the Team page (survey persons, admins) and on the Super Admins card, only while
  the backend has IAC_SYNC_ENABLED on (the API then sends `iac_sync` for each account).

  sync: { status: "synced" | "pending" | "working" | "failed" | "not_synced", role, error, synced_at, next_attempt_at }
  onRetry: async () => void  (copies the account again now)
*/

function when(iso) {
  return iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "";
}

export default function IacSyncBadge({ sync, onRetry }) {
  const [busy, setBusy] = useState(false);
  if (!sync) return null;
  const retry = async () => {
    setBusy(true);
    try {
      await onRetry?.();
    } finally {
      setBusy(false);
    }
  };
  const { status } = sync;
  let chip;
  if (status === "synced") {
    chip = (
      <span className="status-chip is-ok" title={`Copied to iAppsControl${sync.role ? ` as ${sync.role}` : ""}${sync.synced_at ? ` on ${when(sync.synced_at)}` : ""}.`}>
        Synced
      </span>
    );
  } else if (status === "pending" || status === "working") {
    chip = <span className="status-chip is-neutral" title="Being copied to iAppsControl now.">Syncing…</span>;
  } else {
    const auto = status === "failed" && sync.next_attempt_at ? ` Tried again automatically at ${when(sync.next_attempt_at)}.` : "";
    const why = status === "not_synced" ? "Not copied to iAppsControl yet." : `iAppsControl: ${sync.error || "the copy failed"}.`;
    chip = <span className={`status-chip ${status === "failed" ? "is-neg" : "is-warn"}`} title={why + auto}>Not synced</span>;
  }
  const canRetry = status === "failed" || status === "not_synced";
  return (
    <span className="iac-sync">
      {chip}
      {canRetry && onRetry && (
        <button type="button" className="link-btn iac-sync-retry" disabled={busy} onClick={retry}
          title="Copy this account to iAppsControl again now">
          {busy ? "Retrying…" : "Retry"}
        </button>
      )}
    </span>
  );
}
