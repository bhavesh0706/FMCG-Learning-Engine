import axios from "axios";
import { API_BASE_URL } from "./feedbackApi";
import { announceCatalogChanged } from "./appEvents";

// Excel bulk setup for the Super Admin (backend: app/api/setup_import.py).
// axios.create() clients get the sign-in token automatically (services/auth.js).
const api = axios.create({ baseURL: API_BASE_URL });

const form = (file) => {
  const f = new FormData();
  f.append("file", file);
  return f;
};

function save(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** The template (.xlsx), with the Master lists as dropdowns. */
export async function downloadSetupTemplate() {
  const res = await api.get("/org/setup-import/template", { responseType: "blob" });
  save(res.data, "ShelfVoice-setup-template.xlsx");
}

/** Check a filled file: { ok, errors: [{sheet, row, column, message}], summary }. Nothing is saved. */
export const checkSetupFile = (file) => api.post("/org/setup-import/check", form(file)).then((r) => r.data);

/** The same file with its problems highlighted. */
export async function downloadSetupErrors(file) {
  const res = await api.post("/org/setup-import/errors", form(file), { responseType: "blob" });
  save(res.data, `${(file.name || "setup").replace(/\.xlsx$/i, "")}-errors.xlsx`);
}

/** Import: everything is created, or nothing (400 with the errors). */
export async function importSetupFile(file) {
  const res = await api.post("/org/setup-import", form(file));
  announceCatalogChanged();
  return res.data;
}

/** Readable message from an error of these calls. */
export function setupImportError(err, fallback = "Something went wrong. Try again.") {
  const d = err?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (d && typeof d === "object" && typeof d.message === "string") return d.message;
  if (err?.code === "ERR_NETWORK") return `Can't reach the backend at ${API_BASE_URL}.`;
  return fallback;
}
