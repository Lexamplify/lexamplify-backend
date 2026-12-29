// ── Global cookie/CSRF fetch patch ───────────────────────────────────────────
// JWTs live in HttpOnly cookies now — no component reads a token out of
// localStorage to build an Authorization header anymore. This patches the
// global `fetch` once so every existing call site (75+ across the app)
// gets `credentials:'include'` (send the auth cookie) and, for mutating
// methods, the CSRF double-submit header — without editing each call site.
// Also retries once through a silent /api/auth/refresh on a 401, so an
// expired 1-hour access cookie doesn't interrupt a long session.

const API_ORIGIN = (() => {
  try {
    const base = import.meta.env.VITE_API_BASE_URL;
    // If a specific base URL is set (e.g. production), parse its origin.
    // Otherwise, we are using relative paths via Vite proxy, meaning the
    // "backend" origin is simply our own frontend origin.
    if (base) return new URL(base, window.location.origin).origin;
    return window.location.origin;
  } catch {
    return null;
  }
})();

const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
// /api/auth/me is excluded too: AuthContext.refreshSession does its own cookie
// probe + cold-start retry on it, and letting the patch also refresh-and-replay
// on its 401 collided with that (aborted request -> infinite "Opening…" splash).
const AUTH_PATHS_EXCLUDED_FROM_REFRESH = ['/api/auth/login', '/api/auth/refresh', '/api/auth/register', '/api/auth/me'];

function getCsrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)csrf_access_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

// The /api/auth/refresh endpoint is protected by the REFRESH token's CSRF claim,
// which mirrors the (readable) csrf_refresh_token cookie — NOT csrf_access_token.
// Sending the access CSRF there always failed the double-submit check ("CSRF
// double submit tokens do not match"), so the silent refresh never worked:
// every session died at the 1h access-token expiry and "Remember me" (the 30-day
// refresh cookie) was defeated. The refresh endpoint must get THIS token.
function getRefreshCsrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)csrf_refresh_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

const REFRESH_PATH = '/api/auth/refresh';

function isBackendRequest(url) {
  if (!API_ORIGIN) return false;
  try {
    return new URL(url, window.location.href).origin === API_ORIGIN;
  } catch {
    return false;
  }
}

function pathOf(url) {
  try {
    return new URL(url, window.location.href).pathname;
  } catch {
    return '';
  }
}

const nativeFetch = window.fetch.bind(window);
let refreshInFlight = null;

import { readCurrentWorkspaceId } from '../stores/useWorkspaceStore.js';

function buildAuthedInit(init, method, path) {
  const headers = new Headers(init.headers || {});
  if (MUTATING_METHODS.has(method)) {
    // The refresh endpoint validates against the refresh token's CSRF; every
    // other mutating route validates against the access token's.
    const csrf = path === REFRESH_PATH ? getRefreshCsrfToken() : getCsrfToken();
    if (csrf) headers.set('X-CSRF-TOKEN', csrf);
  }
  // Workspace scoping — every backend request carries the current
  // workspace id. The backend ignores it on allowlisted routes.
  if (!headers.has('X-Workspace-Id')) {
    const wid = readCurrentWorkspaceId();
    if (wid != null) headers.set('X-Workspace-Id', String(wid));
  }
  return { ...init, credentials: 'include', headers };
}

// Replies that mean the backend is not up yet (a booting gunicorn worker has
// not registered its blueprints -> 404; Caddy cannot reach it -> 5xx). They say
// NOTHING about whether the session is valid. Kept in step with the same list
// in context/AuthContext.jsx.
const SERVER_WAKING = [404, 500, 502, 503, 504];

// 'ok' the server minted a new access cookie; 'refused' a server that is up
// says this session is over; 'unavailable' we could not find out.
async function silentRefresh() {
  if (!refreshInFlight) {
    refreshInFlight = nativeFetch(`${API_ORIGIN}/api/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
      headers: (() => {
        const h = new Headers();
        const csrf = getRefreshCsrfToken();
        if (csrf) h.set('X-CSRF-TOKEN', csrf);
        return h;
      })(),
    }).finally(() => { refreshInFlight = null; });
  }
  let res;
  try {
    res = await refreshInFlight;
  } catch {
    return 'unavailable'; // network error / abort - the server is restarting
  }
  if (res.ok) return 'ok';
  return SERVER_WAKING.includes(res.status) ? 'unavailable' : 'refused';
}

window.fetch = async (input, init = {}) => {
  const url = typeof input === 'string' ? input : input.url;
  const path = pathOf(url);

  // Only OUR backend's /api/* calls get the auth cookie + X-Workspace-Id /
  // X-CSRF-TOKEN. Never attach them to cross-origin or non-/api requests —
  // e.g. Clerk at clerk.lexamplify.com/v1/*, whose CORS rejects those headers.
  if (!isBackendRequest(url) || !path.startsWith('/api/')) return nativeFetch(input, init);

  const method = (init.method || 'GET').toUpperCase();
  const authedInit = buildAuthedInit(init, method, path);

  const response = await nativeFetch(input, authedInit);

  // Plan enforcement: the backend returns 402 with {code:'plan_limit', plan_limit:{…}}
  // when a tier cap is hit. Surface it app-wide so an upgrade prompt can show,
  // then hand the untouched response back to the caller (we read a clone).
  if (response.status === 402) {
    response.clone().json().then((body) => {
      if (body && body.code === 'plan_limit') {
        try { window.dispatchEvent(new CustomEvent('lx:plan-limit', { detail: body.plan_limit || body })); } catch { /* ignore */ }
      }
    }).catch(() => { /* non-JSON 402 — ignore */ });
  }

  const isAuthRoute = AUTH_PATHS_EXCLUDED_FROM_REFRESH.some((p) => path.startsWith(p));
  if (response.status !== 401 || isAuthRoute) return response;

  // Expired access cookie — try one silent refresh, then replay the
  // original request exactly once.
  //
  // This was the deploy logout, traced live: during a backend restart any
  // /api/* call 401s, the refresh that follows is answered 502 (Caddy, gunicorn
  // down) or 404 (worker still registering blueprints), `!refreshed` read that
  // as "the session has really ended", and one dispatch here signed the whole
  // app out - while the session was perfectly valid, as /api/auth/me proved
  // seconds later. Only a refusal from a server that is UP ends a session; a
  // server we could not reach tells us nothing, so hand the 401 back to the
  // caller and leave the session alone.
  const verdict = await silentRefresh();
  if (verdict === 'refused') {
    try { window.dispatchEvent(new CustomEvent('lexamplify:session-expired')); } catch { /* ignore */ }
    return response;
  }
  if (verdict === 'unavailable') return response;

  return nativeFetch(input, buildAuthedInit(init, method, path));
};

export {};
