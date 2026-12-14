import axios from "axios";
import { API_BASE_URL } from "../config";

// All calls to the FastAPI backend live here, so App.jsx only deals with the UI.
// The backend address comes from VITE_API_BASE_URL (see src/config.js).
// Re-exported so existing imports from this file keep working.
export { API_BASE_URL };

const api = axios.create({
  baseURL: API_BASE_URL,
});

// ============================================================
// VIDEO / AUDIO FEEDBACK
// ============================================================

// POST /video/upload
// Upload media and optionally attach it to a SurveyResponse.
// onProgress receives the upload percentage (0–100).
export async function uploadVideo(
  file,
  onProgress,
  responseId = null,
  sealed = null
) {
  const formData = new FormData();

  formData.append("file", file);
  // Encrypted in the browser: its data key, wrapped with the server's public key
  if (sealed?.wrappedKey) {
    formData.append("key_id", String(sealed.keyId));
    formData.append("wrapped_key", sealed.wrappedKey);
  }

  if (responseId !== null && responseId !== undefined) {
    formData.append(
      "response_id",
      String(responseId)
    );
  }

  const res = await api.post(
    "/video/upload",
    formData,
    {
      onUploadProgress: (e) => {
        if (
          e.total &&
          onProgress
        ) {
          onProgress(
            Math.round(
              (e.loaded / e.total) * 100
            )
          );
        }
      },
    }
  );

  return res.data;
}


// GET /feedback -> list of saved analyses
export async function getFeedbackHistory() {
  const res = await api.get("/feedback");

  return res.data?.feedback || [];
}


// GET /feedback/{id} -> one saved analysis
// with summary, chapters and transcript
export async function getFeedbackById(id) {
  const res = await api.get(
    `/feedback/${id}`
  );

  return res.data;
}


// URL for the <video> tag and download link.
// No request is made here.
export function getFeedbackVideoUrl(id) {
  return `${API_BASE_URL}/feedback/${id}/video`;
}


// DELETE /feedback/{id}
export async function deleteFeedback(id) {
  const res = await api.delete(
    `/feedback/${id}`
  );

  return res.data;
}


// ============================================================
// CATALOG
// ============================================================

// GET /categories
export async function getCategories() {
  const res = await api.get(
    "/categories"
  );

  return res.data || [];
}


// GET /products
// Product checks (admins): feedback about another product than the one selected.
export async function listProductChecks(status = "pending") {
  const res = await api.get("/admin/product-checks", { params: { status } });
  return res.data; // { counts: {pending, unverified}, checks: [...] }
}

export async function getProductCheck(responseId) {
  const res = await api.get(`/admin/product-checks/${responseId}`);
  return res.data;
}

export async function reviewProductCheck(responseId, body) {
  const res = await api.post(`/admin/product-checks/${responseId}/review`, body);
  return res.data;
}

// GET /geo/reverse: the phone/computer position -> a readable place for "Survey location".
export async function reverseGeocode(latitude, longitude) {
  const res = await api.get("/geo/reverse", { params: { lat: latitude, lng: longitude } });
  return res.data; // { label, locality, city, state, country, latitude, longitude }
}

export async function getProducts() {
  const res = await api.get(
    "/products"
  );

  return res.data || [];
}


// GET /products/{productId}
export async function getProduct(
  productId
) {
  const res = await api.get(
    `/products/${productId}`
  );

  return res.data;
}


// GET /products/{productId}/questions
export async function getProductQuestions(
  productId
) {
  const res = await api.get(
    `/products/${productId}/questions`
  );

  return res.data || [];
}


// ============================================================
// SURVEY RESPONDENT
// ============================================================

// POST /surveys/respondents
export async function createRespondent(
  respondentData
) {
  const res = await api.post(
    "/surveys/respondents",
    respondentData
  );

  return res.data;
}


// GET /surveys/respondents/{respondentId}
export async function getRespondent(
  respondentId
) {
  const res = await api.get(
    `/surveys/respondents/${respondentId}`
  );

  return res.data;
}


// ============================================================
// SURVEY RESPONSE
// ============================================================

// POST /surveys/responses
export async function createSurveyResponse(
  responseData
) {
  const res = await api.post(
    "/surveys/responses",
    responseData
  );

  return res.data;
}


// GET /surveys/responses/{responseId}
export async function getSurveyResponse(
  responseId
) {
  const res = await api.get(
    `/surveys/responses/${responseId}`
  );

  return res.data;
}


// PUT /surveys/responses/{responseId}/answers
export async function saveSurveyAnswers(
  responseId,
  answers
) {
  const res = await api.put(
    `/surveys/responses/${responseId}/answers`,
    {
      answers,
    }
  );

  return res.data;
}


// POST /surveys/responses/{responseId}/submit
export async function submitSurveyResponse(
  responseId
) {
  const res = await api.post(
    `/surveys/responses/${responseId}/submit`
  );

  return res.data;
}

// POST /surveys/voice-answers: a recording of the consumer answering -> answers to fill the
// survey form (nothing is saved). questionId: only that question.
export async function voiceAnswers(productId, blob, filename, questionId = null) {
  const form = new FormData();
  form.append("product_id", String(productId));
  if (questionId) form.append("question_id", String(questionId));
  form.append("file", blob, filename);
  const res = await api.post("/surveys/voice-answers", form, { timeout: 15 * 60 * 1000 });
  return res.data;
}
