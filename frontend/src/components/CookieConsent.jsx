import { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import './CookieConsent.css';

/**
 * DPDP-aligned cookie consent banner for LexAmplify.
 *
 * Behaviour
 *  - Shows at the bottom on first visit when no stored choice exists.
 *  - "Accept all", "Reject non-essential", and "Manage preferences"
 *    (expands category toggles).
 *  - Choice persists to localStorage under `lx_cookie_consent_v1`
 *    (all reads/writes are private-mode safe via try/catch).
 *  - Best-effort POST to /api/consent — fire-and-forget, never blocks the UI.
 *  - Re-openable later: any code can `window.dispatchEvent(new Event(OPEN_EVENT))`
 *    (Settings → Security → "Cookie preferences" does this).
 *
 * Analytics gating: other code must call `hasAnalyticsConsent()` (exported
 * below) and only load a tracker when it returns true.
 */

const STORAGE_KEY = 'lx_cookie_consent_v1';
const CONSENT_VERSION = 1;
export const OPEN_EVENT = 'lx:open-cookie-preferences';
const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

// ── Persistence helpers (private-mode safe) ───────────────────────────────────
export function getCookieConsent() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    return parsed;
  } catch {
    return null;
  }
}

/**
 * The single boolean any tracker-loading code should check before loading a
 * non-essential/analytics script. Returns false unless the user has explicitly
 * opted in.
 */
export function hasAnalyticsConsent() {
  const c = getCookieConsent();
  return !!(c && c.analytics === true);
}

function storeConsent(analytics) {
  const payload = {
    version: CONSENT_VERSION,
    necessary: true,
    analytics: !!analytics,
    ts: new Date().toISOString(),
  };
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
  } catch {
    /* private mode / storage blocked — the choice simply isn't remembered */
  }
  return payload;
}

function csrf() {
  try {
    const m = document.cookie.match(/(?:^|;\s*)csrf_access_token=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  } catch {
    return '';
  }
}

// Best-effort, fire-and-forget. Never throws, never blocks the UI.
function postConsent(payload) {
  try {
    const token = csrf();
    fetch(`${API_BASE}/api/consent`, {
      method: 'POST',
      credentials: 'include',
      keepalive: true,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { 'X-CSRF-TOKEN': token } : {}),
      },
      body: JSON.stringify(payload),
    }).catch(() => {});
  } catch {
    /* ignore — persistence is non-critical */
  }
}

// ── Toggle (mirrors the Settings.jsx toggle; accent token, no gradients) ──────
function Switch({ on, disabled, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={() => { if (!disabled && onChange) onChange(!on); }}
      className="lxcc-switch"
      data-on={on ? '1' : '0'}
      style={{ opacity: disabled ? 0.55 : 1, cursor: disabled ? 'not-allowed' : 'pointer' }}
    >
      <span className="lxcc-switch__knob" style={{ left: on ? 21 : 3 }} />
    </button>
  );
}

export default function CookieConsent() {
  const [visible, setVisible] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [analytics, setAnalytics] = useState(false);

  // First-visit detection + re-open listener.
  useEffect(() => {
    const existing = getCookieConsent();
    if (!existing) {
      setVisible(true);
    } else {
      setAnalytics(existing.analytics === true);
    }
    const openPrefs = () => {
      const current = getCookieConsent();
      setAnalytics(current ? current.analytics === true : false);
      setExpanded(true);
      setVisible(true);
    };
    window.addEventListener(OPEN_EVENT, openPrefs);
    return () => window.removeEventListener(OPEN_EVENT, openPrefs);
  }, []);

  const finish = useCallback((analyticsChoice) => {
    const payload = storeConsent(analyticsChoice);
    postConsent(payload);
    setAnalytics(analyticsChoice);
    setExpanded(false);
    setVisible(false);
  }, []);

  if (!visible) return null;

  return (
    <div className="lxcc" role="dialog" aria-modal="false" aria-label="Cookie consent" aria-live="polite">
      <div className="lxcc__card">
        <div className="lxcc__head">
          <h2 className="lxcc__title">Cookies on LexAmplify</h2>
          <p className="lxcc__text">
            We use strictly necessary cookies to keep you signed in and to protect your account.
            With your consent we would also use non-essential cookies to understand how the product
            is used so we can improve it. You are in control — read our{' '}
            <Link to="/privacy" className="lxcc__link">Cookie &amp; Privacy Policy</Link>.
          </p>
        </div>

        {expanded && (
          <div className="lxcc__cats">
            <div className="lxcc__cat">
              <div className="lxcc__cat-body">
                <div className="lxcc__cat-title">
                  Strictly necessary
                  <span className="lxcc__pill">Always on</span>
                </div>
                <div className="lxcc__cat-desc">
                  Session and authentication cookies, plus the anti-CSRF token, that are required
                  for sign-in, security and the core service to work. These cannot be switched off.
                </div>
              </div>
              <Switch on disabled label="Strictly necessary cookies (always on)" />
            </div>

            <div className="lxcc__cat">
              <div className="lxcc__cat-body">
                <div className="lxcc__cat-title">Analytics / non-essential</div>
                <div className="lxcc__cat-desc">
                  Help us measure feature usage and reliability so we can improve LexAmplify.
                  Off by default — nothing in this category runs unless you turn it on.
                </div>
              </div>
              <Switch
                on={analytics}
                onChange={setAnalytics}
                label="Analytics and non-essential cookies"
              />
            </div>
          </div>
        )}

        <div className="lxcc__actions">
          {!expanded ? (
            <>
              <button
                type="button"
                className="lxcc__btn lxcc__btn--ghost"
                onClick={() => setExpanded(true)}
              >
                Manage preferences
              </button>
              <div className="lxcc__actions-right">
                <button
                  type="button"
                  className="lxcc__btn lxcc__btn--ghost"
                  onClick={() => finish(false)}
                >
                  Reject non-essential
                </button>
                <button
                  type="button"
                  className="lxcc__btn lxcc__btn--primary"
                  onClick={() => finish(true)}
                >
                  Accept all
                </button>
              </div>
            </>
          ) : (
            <>
              <button
                type="button"
                className="lxcc__btn lxcc__btn--ghost"
                onClick={() => finish(false)}
              >
                Reject non-essential
              </button>
              <div className="lxcc__actions-right">
                <button
                  type="button"
                  className="lxcc__btn lxcc__btn--ghost"
                  onClick={() => finish(true)}
                >
                  Accept all
                </button>
                <button
                  type="button"
                  className="lxcc__btn lxcc__btn--primary"
                  onClick={() => finish(analytics)}
                >
                  Save preferences
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
