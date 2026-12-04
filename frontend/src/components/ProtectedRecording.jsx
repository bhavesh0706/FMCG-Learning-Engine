import { useEffect, useState } from "react";
import axios from "axios";
import { API_BASE_URL } from "../config";
import { getSession } from "../services/auth";

/*
  A consumer recording: stored encrypted, played without a passkey (backend api/recordings.py; the
  same rule in the mobile app's widgets/protected_recording.dart).

    Super Admin and Admins: any recording.  Survey person: the recordings of their own surveys.
    The player loads straight away: the server checks the role, then streams the recording decrypted
    (a 10-minute link for this recording only; no download, no caching). Every play is logged.

  children(src) renders the player once it's ready, so pages keep their own player and timeline.
*/

const api = axios.create({ baseURL: API_BASE_URL });

const reason = (err, fallback) => {
  const d = err?.response?.data?.detail;
  return typeof d === "string" ? d : d?.message || fallback;
};

export default function ProtectedRecording({ feedbackId, isVideo, children }) {
  const role = getSession()?.user?.role;
  const canPlay = role === "admin" || role === "client" || role === "executive";
  const [src, setSrc] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setSrc("");
    setError("");
    if (!canPlay) return undefined;
    let alive = true;
    setBusy(true);
    api.post(`/recordings/${feedbackId}/authorise`, {})
      .then(({ data }) => alive && setSrc(`${API_BASE_URL}${data.stream_url}`))
      .catch((err) => alive && setError(reason(err, "The recording couldn't be loaded. Check the connection and try again.")))
      .finally(() => alive && setBusy(false));
    return () => { alive = false; };
  }, [feedbackId, canPlay, attempt]);

  if (src) return children(src);
  return (
    <div className="protected-rec">
      <span className="protected-rec-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="22" height="22"><path d="M8 5.5v13l10-6.5z" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" /></svg>
      </span>
      <div className="protected-rec-text">
        <strong>{isVideo ? "Video" : "Audio"} recording</strong>
        <span>{!canPlay ? "Protected for the customer's privacy." : busy ? "Loading the recording…" : "Stored encrypted. Every play is logged."}</span>
        {error && <span className="form-error" role="alert">{error}</span>}
      </div>
      {canPlay && error && (
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setAttempt((n) => n + 1)} disabled={busy}>
          {busy ? "Opening…" : "Try again"}
        </button>
      )}
    </div>
  );
}
