import { useState } from "react";
import Modal from "./Modal";
import { approveSurvey } from "../services/productFeedbackApi";

/*
  Admin: approve a survey's feedback (backend POST /product-feedback/surveys/{id}/approve), the same kind of
  popup as Reject. Only approved feedback goes into the consolidated report; it can still be rejected later.
*/
export default function ApproveSurveyDialog({ survey, onClose, onApproved }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rating = survey.feedback?.overall_rating;

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await approveSurvey(survey.response_id);
      onApproved?.(result);
    } catch (err) {
      const d = err?.response?.data?.detail;
      setError(typeof d === "string" ? d : "The feedback couldn't be approved. Try again.");
      setBusy(false);
    }
  };

  return (
    <Modal icon="approve"
      size="md"
      title={`Approve ${survey.respondent_label}'s feedback?`}
      subtitle={[survey.product_name, survey.executive_name && `by ${survey.executive_name}`].filter(Boolean).join(" · ")}
      onClose={busy ? () => {} : onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="btn btn-approve" data-enter-default onClick={submit} disabled={busy}>{busy ? "Approving…" : "Approve feedback"}</button>
      </>}
    >
      <p className="approve-note">
        The feedback goes into the consolidated report of {survey.product_name || "this product"}. The Super Admin sees it once
        you approve that survey's report in Report Approvals. You can still reject it later.
      </p>
      {(rating != null || survey.feedback?.summary) && (
        <div className="approve-summary">
          {rating != null && <strong>{Number(rating).toFixed(1)} / 5</strong>}
          {survey.feedback?.summary && <span>{survey.feedback.summary}</span>}
        </div>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
    </Modal>
  );
}
