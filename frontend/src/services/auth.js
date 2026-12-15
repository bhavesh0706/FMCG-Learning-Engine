import axios from "axios";
import { API_BASE_URL } from "../config";
import { getCurrentMenu } from "./currentPage";

/*
  Web session: who is signed in, and the login token on every API request.

  This file must be the FIRST import in App.jsx: it equips axios before any
  other API file creates its client, so feedbackApi.js, teamApi.js, etc. all
  send the token without changes. If the server says the session is no longer
  valid (expired, or the account was disabled), the app returns to sign-in.
*/

/*
  The session lives in sessionStorage: it belongs to ONE browser tab.
    - Two tabs can be signed in as two different people (an admin and an executive)
      and stay that way through refreshes; they never take over each other.
    - Opening the app in a new tab or window always asks to sign in.
  Only "recently used accounts" (name, role, mobile/email) are kept on the device, to make
  signing in quicker. Their passwords only in demo mode (development server), see below.
*/
const KEY = "fmcg.session";
const RECENT_KEY = "fmcg.recentAccounts";
const listeners = new Set();
let session = load();
let signOutReason = "";

function load() {
  try {
    // One-time clean-up: older versions kept the session for every tab.
    localStorage.removeItem(KEY);
  } catch {
    // ignore
  }
  try {
    const s = JSON.parse(sessionStorage.getItem(KEY) || "null");
    return s?.token && s?.user ? s : null;
  } catch {
    return null;
  }
}

function save(next) {
  // Pages and actions iAppsControl allows (phase 2; null when it isn't used). A response
  // without them (password change) keeps the ones already known for the same person.
  if (next && next.permissions === undefined && session?.user?.id === next.user?.id) {
    next = { ...next, permissions: session?.permissions ?? null };
  }
  session = next;
  try {
    if (next) sessionStorage.setItem(KEY, JSON.stringify(next));
    else sessionStorage.removeItem(KEY);
  } catch {
    // storage blocked: the session lasts until the page is reloaded
  }
  if (next?.user) rememberAccount(next.user);
  listeners.forEach((fn) => fn(session));
}

/* ---------- Recently used accounts on this device (no passwords) ---------- */

export function recentAccounts() {
  try {
    const list = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(list) ? list.slice(0, 6) : [];
  } catch {
    return [];
  }
}

function rememberAccount(user) {
  const identifier = user.mobile || user.email;
  if (!identifier) return;
  const role = user.role === "admin" ? "Admin" : user.role === "client" ? "Super Admin" : "Survey person";
  const entry = { identifier, name: user.name, role };
  try {
    const rest = recentAccounts().filter((a) => a.identifier !== identifier);
    localStorage.setItem(RECENT_KEY, JSON.stringify([entry, ...rest].slice(0, 6)));
  } catch {
    // ignore
  }
}

export function forgetAccount(identifier) {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(recentAccounts().filter((a) => a.identifier !== identifier)));
  } catch {
    // ignore
  }
  rememberDemoPassword(identifier, null);
}

/* ---------- Demo only: the password of a recently used account ----------
  On the development server (npm run dev), or when VITE_DEMO_REMEMBER_PASSWORDS=true, tapping a
  recently used account also fills in its password, so demos don't need it typed again and again.
  A production build never keeps passwords (anyone using this browser could read them). */
const DEMO_PASSWORDS_KEY = "fmcg.demoPasswords";
export const DEMO_PASSWORDS = Boolean(import.meta.env.DEV) || import.meta.env.VITE_DEMO_REMEMBER_PASSWORDS === "true";

function demoPasswords() {
  try {
    const all = JSON.parse(localStorage.getItem(DEMO_PASSWORDS_KEY) || "{}");
    return all && typeof all === "object" ? all : {};
  } catch {
    return {};
  }
}

function rememberDemoPassword(identifier, password) {
  if (!identifier) return;
  try {
    if (!DEMO_PASSWORDS) {
      localStorage.removeItem(DEMO_PASSWORDS_KEY); // a production build clears anything kept earlier
      return;
    }
    const all = demoPasswords();
    if (password) all[identifier] = password;
    else delete all[identifier];
    localStorage.setItem(DEMO_PASSWORDS_KEY, JSON.stringify(all));
  } catch {
    // ignore
  }
}

// Demo accounts' passwords from frontend/.env.local (VITE_DEMO_PASSWORDS, git-ignored): development server only,
// so a production build never contains them. Remove that line before delivering to the client.
const DEMO_ACCOUNTS = (() => {
  if (!import.meta.env.DEV) return {};
  try {
    return JSON.parse(import.meta.env.VITE_DEMO_PASSWORDS || "{}") || {};
  } catch {
    return {};
  }
})();

/** The kept password of a recently used account ("" when none, or outside demo mode). */
export const demoPassword = (identifier) =>
  (DEMO_PASSWORDS ? demoPasswords()[identifier] || DEMO_ACCOUNTS[String(identifier || "").trim()] || "" : "");

export const getSession = () => session;
export const getToken = () => session?.token || null;
export const isAdmin = (s = session) => s?.user?.role === "admin";

export function onSessionChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Why the last session ended (shown once on the sign-in page). */
export function takeSignOutReason() {
  const r = signOutReason;
  signOutReason = "";
  return r;
}

/** Removes the page part of the address (#/projects), so the next sign-in opens the role's first page. */
function clearPageAddress() {
  try {
    if (window.location.hash) window.history.replaceState(null, "", window.location.pathname + window.location.search);
  } catch { /* no history API: nothing to clear */ }
}

export function signOut(reason = "") {
  signOutReason = reason;
  const token = getToken();
  // The next sign-in always starts on the role's first page (Take survey, Home, Overview), never on
  // the page this person was on. Cleared before and again after the app has closed, because the
  // closing app can write its page back into the address once more.
  clearPageAddress();
  save(null);
  setTimeout(clearPageAddress, 0);
  // Unsaved drafts (e.g. a recipe being edited) are kept until sign-out, in every browser.
  try {
    for (const store of [localStorage, sessionStorage]) {
      Object.keys(store).filter((k) => k.startsWith("fmcg.draft.")).forEach((k) => store.removeItem(k));
    }
  } catch { /* storage unavailable */ }
  // End the token on the server too, so it stops working at once (not only when
  // it expires). Best effort: signing out works offline as well.
  if (token && !reason) {
    axios.post(`${API_BASE_URL}/auth/logout`, null, { headers: { Authorization: `Bearer ${token}` } }).catch(() => {});
  }
}

/* ---------- Token on every request, from every axios client ---------- */

const DATA_CHANGED = "fmcg:data-changed";

/** Runs fn after any successful change saved through the API (debounced). Returns an unsubscribe. */
export function onDataChanged(fn, delay = 250) {
  let timer = null;
  const handler = (e) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(e.detail), delay);
  };
  window.addEventListener(DATA_CHANGED, handler);
  return () => {
    clearTimeout(timer);
    window.removeEventListener(DATA_CHANGED, handler);
  };
}

function equip(instance) {
  instance.interceptors.request.use((config) => {
    const token = getToken();
    if (token) {
      config.headers = config.headers || {};
      config.headers.Authorization = `Bearer ${token}`;
      const page = getCurrentMenu(); // services/currentPage.js
      if (page) config.headers["X-ShelfVoice-Page"] = page;
    }
    return config;
  });
  instance.interceptors.response.use(
    (res) => {
      // Every saved change (upload, save, delete …) is announced, so views that summarise other
      // data (e.g. a product's setup steps) refresh at once: onDataChanged() below.
      const method = String(res?.config?.method || "get").toLowerCase();
      if (method !== "get" && method !== "head" && typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent(DATA_CHANGED, { detail: { url: String(res.config.url || ""), method } }));
      }
      return res;
    },
    (err) => {
      const url = String(err?.config?.url || "");
      if (err?.response?.status === 401 && getToken() && !url.includes("/auth/login") && !url.includes("/auth/setup")) {
        signOut("Your session ended or your account was changed. Please sign in again.");
      }
      return Promise.reject(err);
    }
  );
  return instance;
}

equip(axios);
const originalCreate = axios.create.bind(axios);
axios.create = (...args) => equip(originalCreate(...args));

/** Media (audio/video elements) can't send headers: add the token to the address. */
export function withToken(url) {
  const token = getToken();
  if (!url || !token) return url;
  const page = getCurrentMenu();
  return `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}${page ? `&sv_page=${encodeURIComponent(page)}` : ""}`;
}

/* ---------- Sign-in API (base URL passed in, to avoid importing other API files here) ---------- */

function message(err, fallback) {
  const d = err?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace("Value error, ", "");
  if (err?.code === "ERR_NETWORK") return `Can't reach the server at ${API_BASE_URL}. Check that the backend is running.`;
  return fallback;
}

export async function getSetupStatus(base) {
  const res = await axios.get(`${base}/auth/setup-status`);
  return res.data;
}

export async function signIn(base, identifier, password) {
  try {
    const res = await axios.post(`${base}/auth/login`, { identifier: identifier.trim(), password });
    clearPageAddress(); // every sign-in starts on the role's first page
    save({ token: res.data.token, user: res.data.user, permissions: res.data.permissions || null });
    // demo mode: keep the password under the identifier the Recently Used card shows (mobile, else email)
    rememberDemoPassword(res.data.user?.mobile || res.data.user?.email || identifier.trim(), password);
    return res.data.user;
  } catch (err) {
    throw new Error(message(err, "Sign-in failed. Try again."), { cause: err });
  }
}

// Forgot password (Admin and Super Admin): a 6-digit code is emailed, then code + new password.
export async function requestPasswordCode(base, email) {
  try {
    const res = await axios.post(`${base}/auth/password-reset/request`, { email: email.trim() });
    return res.data.detail;
  } catch (err) {
    throw new Error(message(err, "Couldn't send the code. Try again."), { cause: err });
  }
}

export async function resetPassword(base, email, code, newPassword) {
  try {
    const res = await axios.post(`${base}/auth/password-reset/confirm`, { email: email.trim(), code: code.trim(), new_password: newPassword });
    return res.data.detail;
  } catch (err) {
    throw new Error(message(err, "The password couldn't be changed. Try again."), { cause: err });
  }
}

// Simple mode (no real emails yet; off in production): mobile number or email + new password.
export async function resetPasswordSimple(base, identifier, newPassword) {
  try {
    const res = await axios.post(`${base}/auth/password-reset/simple`, { identifier: identifier.trim(), new_password: newPassword });
    return res.data.detail;
  } catch (err) {
    throw new Error(message(err, "The password couldn't be changed. Try again."), { cause: err });
  }
}

export async function createFirstAdmin(base, name, identifier, password) {
  try {
    const res = await axios.post(`${base}/auth/setup`, { name: name.trim(), identifier: identifier.trim(), password });
    clearPageAddress();
    save({ token: res.data.token, user: res.data.user });
    rememberDemoPassword(res.data.user?.mobile || res.data.user?.email, password); // demo mode: keep it
    return res.data.user;
  } catch (err) {
    throw new Error(message(err, "The admin account couldn't be created."), { cause: err });
  }
}

/**
 * Latest name / role / permissions from the server (an admin may have changed them).
 * `fresh` asks the server to check iAppsControl now instead of using its short-lived copy.
 */
export async function refreshMe(base, { fresh = false } = {}) {
  if (!getToken()) return null;
  try {
    const res = await axios.get(`${base}/auth/me`, fresh ? { params: { fresh: 1 } } : undefined);
    // The server hands out a fresh token once the current one is a day old.
    save({ token: res.data.token || getToken(), user: res.data.user, permissions: res.data.permissions || null });
    return res.data.user;
  } catch {
    return session?.user || null; // offline: keep what we have; 401 already signs out
  }
}

/**
 * Choose a new password (the organization's first sign-in, or its Account page).
 * Every other sign-in of the account ends; this browser gets a new token.
 */
export async function changePassword(base, currentPassword, newPassword) {
  try {
    const res = await axios.post(`${base}/auth/change-password`, { current_password: currentPassword, new_password: newPassword });
    save({ token: res.data.token, user: res.data.user });
    rememberDemoPassword(res.data.user?.mobile || res.data.user?.email, newPassword); // demo mode: keep the new one
    return res.data.user;
  } catch (err) {
    throw new Error(message(err, "The password couldn't be changed. Try again."), { cause: err });
  }
}

/** Signed in but forgot the password: a 6-digit code is emailed to this account. */
export async function sendMyPasswordCode(base) {
  try {
    const res = await axios.post(`${base}/auth/me/password-code`);
    return res.data; // { sent, email, detail }
  } catch (err) {
    throw new Error(message(err, "Couldn't send the code. Try again."), { cause: err });
  }
}

/** New password with the emailed code (no current password needed). This browser stays signed in. */
export async function changePasswordWithCode(base, code, newPassword) {
  try {
    const res = await axios.post(`${base}/auth/change-password`, { code: code.trim(), new_password: newPassword });
    save({ token: res.data.token, user: res.data.user });
    rememberDemoPassword(res.data.user?.mobile || res.data.user?.email, newPassword); // demo mode: keep the new one
    return res.data.user;
  } catch (err) {
    throw new Error(message(err, "The password couldn't be changed. Try again."), { cause: err });
  }
}

/** Simple mode (no real emails yet): signed in, set a new password directly. This browser stays signed in. */
export async function changePasswordSimple(base, newPassword) {
  try {
    const res = await axios.post(`${base}/auth/change-password`, { new_password: newPassword });
    save({ token: res.data.token, user: res.data.user });
    rememberDemoPassword(res.data.user?.mobile || res.data.user?.email, newPassword); // demo mode: keep the new one
    return res.data.user;
  } catch (err) {
    throw new Error(message(err, "The password couldn't be changed. Try again."), { cause: err });
  }
}

/** Sign out on every device (this browser too). */
export async function signOutEverywhere(base) {
  try {
    await axios.post(`${base}/auth/logout-all`);
  } finally {
    signOut("You were signed out on every device. Please sign in again.");
  }
}
