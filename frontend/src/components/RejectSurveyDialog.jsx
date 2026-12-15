import { useState } from "react";
import Modal from "./Modal";
import { rejectSurvey } from "../services/productFeedbackApi";

/*
  Admin: reject a survey's feedback instead of deleting it (backend POST /product-feedback/surveys/{id}/reject).
  The survey, its answers, analysis and recording are kept, but it leaves every count and report (the
  consolidated report too). Optionally the survey person is asked to take the consumer's feedback again:
  they're notified and the response is open to them again.
*/
export default function RejectSurveyDialog({ survey, onClose, onRejected }) {
  const [reason, setReason] = useState("");
  const [retake, setRetake] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const who = survey.executive_name || "the survey person";

  const submit = async () => {
    if (reason.trim().length < 3) {
      setError("Write why this feedback is rejected (the survey person sees it).");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await rejectSurvey(survey.response_id, reason.trim(), retake);
      onRejected?.(result);
    } catch (err) {
      const d = err?.response?.data?.detail;
      setError(typeof d === "string" ? d : "The feedback couldn't be rejected. Try again.");
      setBusy(false);
    }
  };

  return (
    <Modal icon="delete"
      size="md"
      title={`Reject ${survey.respondent_label}'s feedback?`}
      subtitle={[survey.product_name, survey.executive_name && `by ${survey.executive_name}`].filter(Boolean).join(" · ")}
      onClose={busy ? () => {} : onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="btn btn-danger" onClick={submit} disabled={busy}>{busy ? "Rejecting…" : "Reject feedback"}</button>
      </>}
    >
      <p className="reject-note">
        Nothing is deleted. The feedback is taken out of every count and report, including the consolidated report.
        A rejection can't be undone.
      </p>
      <label className="field">
        <span className="field-label">Why is it rejected? <span className="req" aria-hidden="true">*</span></span>
        <textarea className="input" rows={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="e.g. The consumer didn't taste the product, or the recording is about another product" />
      </label>
      <label className={`check-row${retake ? " is-on" : ""}`}>
        <input type="checkbox" checked={retake} onChange={(e) => setRetake(e.target.checked)} />
        <span><strong>Ask {who} to take this feedback again</strong>
          <span className="muted small"> · they're notified, and this response opens again in their assigned count</span></span>
      </label>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}
