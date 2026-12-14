import axios from "axios";
import { API_BASE_URL } from "./feedbackApi";

// Product-wise feedback history and consolidated reports (backend: app/api/product_feedback.py).
const api = axios.create({ baseURL: API_BASE_URL });

// GET /product-feedback -> { products: [...], unlinked_count }
export async function getProductFeedbackList() {
  const res = await api.get("/product-feedback");
  return res.data;
}

// GET /product-feedback/{id}[?round=N] -> { product, summary, responses: [...], report, rounds, round }
export async function getProductFeedback(productId, round = null) {
  const res = await api.get(`/product-feedback/${productId}`, { params: round != null ? { round } : {} });
  return res.data;
}

// POST /product-feedback/{id}/consolidate[?round=N] -> the new report (takes 1-3 minutes)
export async function generateConsolidatedReport(productId, round = null) {
  const res = await api.post(`/product-feedback/${productId}/consolidate`, null, {
    params: round != null ? { round } : {},
    timeout: 15 * 60 * 1000,
  });
  return res.data;
}

// GET /product-feedback/unlinked -> { feedback: [...] } recordings not linked to a survey
export async function getUnlinkedFeedback() {
  const res = await api.get("/product-feedback/unlinked");
  return res.data;
}

// GET /product-feedback/surveys -> { surveys: [...], total } every survey, newest first
export async function getRecentSurveys(limit = 500) {
  const res = await api.get("/product-feedback/surveys", { params: { limit } });
  return res.data;
}

// POST /product-feedback/surveys/{id}/reject: the survey is kept but leaves every count and report;
// retake asks the survey person to take the consumer's feedback again
export async function rejectSurvey(responseId, reason, retake) {
  const res = await api.post(`/product-feedback/surveys/${responseId}/reject`, { reason, retake: Boolean(retake) });
  return res.data;
}

// POST /product-feedback/surveys/{id}/approve: the feedback goes into the consolidated reports
export async function approveSurvey(responseId) {
  const res = await api.post(`/product-feedback/surveys/${responseId}/approve`);
  return res.data;
}

// POST /product-feedback/surveys/{id}/restore: undoes a rejection (it waits for approval again)
export async function restoreSurvey(responseId) {
  const res = await api.post(`/product-feedback/surveys/${responseId}/restore`);
  return res.data;
}

// GET /product-feedback/{productId}/reports/{reportId}/breakdown?by=gender&value=Female
// -> the consolidated report recounted for one breakdown group
export async function getReportBreakdown(productId, reportId, by, value) {
  const res = await api.get(`/product-feedback/${productId}/reports/${reportId}/breakdown`, { params: { by, value } });
  return res.data;
}
