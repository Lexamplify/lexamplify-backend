import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { waitUntilAwake, startHeartbeat } from '../utils/warmServer';
import { isPreviewMode, PREVIEW_USER } from '../utils/devPreview';

export const AuthContext = createContext(null);

const PREVIEW = isPreviewMode();

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '';

// Replies that mean "the server is not up yet", never "you are signed out":
// 404 because a booting worker has not registered the blueprints, 5xx because
// Caddy cannot reach gunicorn or the app is mid-restart.
const SERVER_WAKING = [404, 500, 502, 503, 504];
// Replies from a server that IS up, saying this session is over.
const SIGNED_OUT = [401, 403, 422];

/**
 * Global session state, rehydrated from the HttpOnly cookie on every page
 * load via GET /api/auth/me — never from localStorage (there is no token
 * to read; the cookie is invisible to JS by design).
 *
 * isInitializing starts true and only flips false once that first /me
 * call resolves (success or failure). Components that gate on auth state
 * (route guards, the LexAmplify FAB, etc.) MUST check isInitializing first —
 * checking `!user` alone during the initial async check would read as
 * "logged out" for a fraction of a second on every reload and could
 * trigger a premature redirect/hide before the cookie is ever verified.
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(PREVIEW ? PREVIEW_USER : null);
  const [isInitializing, setIsInitializing] = useState(!PREVIEW);
  // "We never got an answer" is NOT "you are signed out". Until the server says
  // one way or the other, a protected route must wait rather than eject the
  // person to the login page — see the comment on the retry loop below.
  const [authUnknown, setAuthUnknown] = useState(false);
  // Bumped after each background retry so the retry effect re-runs: without it
  // the effect only ever fired once (authUnknown stays true, so the dependency
  // never changes) and a single failed retry left the splash up for good.
  const [authRetry, setAuthRetry] = useState(0);

  // A sleeping server (Render) / database (Neon) answers /me slowly, with a 5xx, or not at all. That is NOT
  // "logged out": treating it that way threw people back to the login page although their session was fine.
  // Only a real 401/403/404 (after the silent refresh in authFetch already tried) means signed out. Anything
  // else keeps the splash up, wakes the server and retries.
  const refreshSession = useCallback(async () => {
    // Was: 8 tries x 30s timeout + 60s waitUntilAwake between each = the
    // splash could hang for several MINUTES on a backend that is simply
    // down. For local dev that is forever; for a sleeping Render server
    // 3 tries x 6s + 10s wake-wait = ~50s worst case is still enough.
    // After the last try the finally still flips isInitializing=false so
    // the UI unblocks instead of staying stuck on the splash.
    // Every try used to abort at 6s. A gunicorn worker that has just restarted
    // takes considerably longer than that to answer its first request (measured
    // on the box: ~25s), so all three tries aborted, the loop fell through with
    // `user` still null, and a signed-in advocate was thrown to /login while
    // their session was perfectly valid. Give later tries more room, and keep
    // track of whether the server ever actually answered.
    const TIMEOUTS = [8000, 15000, 25000];
    const MAX_TRIES = TIMEOUTS.length;
    let triedRefresh = false;
    let answered = false;
    try {
      for (let i = 1; i <= MAX_TRIES; i += 1) {
        try {
          const res = await fetch(`${API_BASE_URL}/api/auth/me`, { credentials: 'include', signal: AbortSignal.timeout(TIMEOUTS[i - 1]) });
          // A reply is not the same as an ANSWER. Measured on the box during a
          // restart: Caddy answers 502 while gunicorn is down, and a worker
          // that is still registering blueprints answers 404 for a route that
          // does exist. Both used to be read as "signed out" - 404 was even in
          // the definitive list - and logged out an advocate whose session was
          // valid. Only a reply from a server that is actually up counts.
          if (!SERVER_WAKING.includes(res.status)) answered = true;
          if (res.ok) {
            const data = await res.json();
            setUser(data.user || null);
            setAuthUnknown(false);
            return;
          }
          if (SERVER_WAKING.includes(res.status)) {
            setAuthUnknown(true);
            if (i === MAX_TRIES) return;
            await waitUntilAwake({ force: true, deadlineMs: 10000 });
            continue;
          }
          if (SIGNED_OUT.includes(res.status)) {
            // An expired ACCESS cookie 401s /me, but a "Remember me" session
            // still has a valid 30-day REFRESH cookie. /me is excluded from
            // authFetch's auto-refresh, so do it here once: mint a fresh access
            // cookie, then retry /me. Only if refresh itself fails is the
            // session truly over. Without this, every browser restart looked
            // like a logout even when the person asked to be remembered.
            if (!triedRefresh) {
              triedRefresh = true;
              // This was the real cause of the deploy logout, measured live: an
              // expired access cookie 401s /me, the refresh then had 6s, a
              // just-restarted gunicorn worker took 33s to answer its first
              // request, the fetch aborted, and the `catch` fell straight
              // through to "signed out" - so a valid 30-day Remember-me
              // session was thrown away because the server was merely slow.
              // Give it real time, and NEVER read an unanswered refresh as a
              // logout: only a refresh the server actually refused ends the
              // session.
              let rr = null;
              for (const ms of [10000, 20000]) {
                try {
                  rr = await fetch(`${API_BASE_URL}/api/auth/refresh`, { method: 'POST', credentials: 'include', signal: AbortSignal.timeout(ms) });
                  break;
                } catch { rr = null; }
              }
              if (rr && rr.ok) continue; // retry /me with the new access cookie
              // No answer, or an answer from a server that is still coming up,
              // tells us nothing about the session - do not end it on that.
              if (!rr || SERVER_WAKING.includes(rr.status)) { setAuthUnknown(true); return; }
            }
            setUser(null); setAuthUnknown(false); return;
          }
        } catch { /* network error or timeout - the server is waking */ }
        if (i === MAX_TRIES) break;
        await waitUntilAwake({ force: true, deadlineMs: 10000 });
      }
      // Could not reach the server at all. "Stay on whatever we had" was the
      // right intent but the wrong effect: on a first load what we had is null,
      // so it logged the person out. Say plainly that we do not know, so the
      // guards hold the splash instead of redirecting, and keep trying.
      if (!answered) setAuthUnknown(true);
    } finally {
      setIsInitializing(false);
    }
  }, []);

  // Keep trying quietly while the answer is unknown, so a person who loaded the
  // app during a deploy is restored on their own instead of having to reload.
  useEffect(() => {
    if (!authUnknown) return undefined;
    const wait = Math.min(5000 * (authRetry + 1), 20000);
    const t = setTimeout(async () => {
      await refreshSession();
      setAuthRetry((n) => n + 1);
    }, wait);
    return () => clearTimeout(t);
  }, [authUnknown, authRetry, refreshSession]);

  useEffect(() => { if (user) startHeartbeat(); }, [user]);

  // authFetch raises this when a refresh fails: the session is over, so drop the user and the route guard sends them to sign in.
  useEffect(() => {
    const onExpired = () => setUser(null);
    window.addEventListener('lexamplify:session-expired', onExpired);
    return () => window.removeEventListener('lexamplify:session-expired', onExpired);
  }, []);

  useEffect(() => {
    if (PREVIEW) return; // dev preview: skip the backend /me call entirely
    refreshSession();
  }, [refreshSession]);

  const logout = useCallback(async () => {
    try {
      await fetch(`${API_BASE_URL}/api/auth/logout`, { method: 'POST', credentials: 'include' });
    } catch {
      // Best-effort — clear local state regardless of network outcome.
    }
    setUser(null);
  }, []);

  const value = {
    user,
    isAuthenticated: !!user,
    isInitializing,
    authUnknown,
    // Legacy alias — some components were written expecting `authLoading`.
    authLoading: isInitializing,
    setUser,
    refreshSession,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return ctx;
}
