// Subscription + PayU billing API client. Auth cookies + CSRF header are injected
// automatically by the global fetch patch (utils/authFetch.js) for any /api/ path,
// so these are thin wrappers (same pattern as adminApi.js).
const BASE = import.meta.env.VITE_API_BASE_URL || '';

async function j(res) {
  let d = {};
  try { d = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw new Error(d.message || d.error || `Request failed (${res.status})`);
  return d;
}
const post = (url, body) => fetch(`${BASE}${url}`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
}).then(j);

// ── customer ──────────────────────────────────────────────────────────────
export const getPlans  = ()      => fetch(`${BASE}/api/subscription/plans`).then(j);
export const getStatus = ()      => fetch(`${BASE}/api/subscription/status`).then(j);
export const checkout  = (body)  => post('/api/subscription/checkout', body);
export const cancelSub = ()      => post('/api/subscription/cancel', {});

// ── admin ───────────────────────────────────────────────────────────────────
export const adminListSubs = (params = {}) => {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  return fetch(`${BASE}/api/admin/subscriptions${qs ? `?${qs}` : ''}`).then(j);
};
export const adminMetrics  = ()        => fetch(`${BASE}/api/admin/subscriptions/metrics`).then(j);
export const adminSubDetail = (id)     => fetch(`${BASE}/api/admin/subscriptions/${id}`).then(j);
export const adminCancelSub = (id)     => post(`/api/admin/subscriptions/${id}/cancel`, {});
export const adminExtendSub = (id, days) => post(`/api/admin/subscriptions/${id}/extend`, { days });
export const adminRefund    = (txnid, body) => post(`/api/admin/transactions/${txnid}/refund`, body || {});
export const adminRunRenewals = ()     => post('/api/admin/subscriptions/run-renewals', {});
export const adminChargeNow   = (id, body) => post(`/api/admin/subscriptions/${id}/charge-now`, body || {});
export const adminBillingUsers = ()         => fetch(`${BASE}/api/admin/billing/users`).then(j);
export const adminSetPrice     = (uid, body) => post(`/api/admin/billing/users/${uid}/price`, body || {});

// ── anonymous visitor capture (server-side + GA/GTM) ─────────────────────────
// Stable anonymous id so repeat pageviews from one browser can be de-duped
// server-side without any login.
export function getVisitorId() {
  try {
    let v = localStorage.getItem('lex_vid');
    if (!v) {
      v = (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
        : `v-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      localStorage.setItem('lex_vid', v);
    }
    return v;
  } catch { return null; }
}

// UTM + referrer + path. HashRouter can carry the query after the '#', so read both.
export function captureContext() {
  let search = '', hashQ = '';
  try { search = window.location.search || ''; } catch { /* noop */ }
  try { hashQ = (window.location.hash.split('?')[1]) || ''; } catch { /* noop */ }
  const p = new URLSearchParams(search);
  const h = new URLSearchParams(hashQ);
  const g = (k) => p.get(k) || h.get(k) || undefined;
  return {
    visitor_id: getVisitorId(),
    path: (() => { try { return window.location.hash || window.location.pathname; } catch { return undefined; } })(),
    referrer: (() => { try { return document.referrer || undefined; } catch { return undefined; } })(),
    utm_source: g('utm_source'), utm_medium: g('utm_medium'),
    utm_campaign: g('utm_campaign'), utm_term: g('utm_term'), utm_content: g('utm_content'),
  };
}

// Fire a visitor event: server capture (best-effort, never throws) + GA/GTM
// (no-ops silently when no gtag/dataLayer is present on the page yet).
export function trackVisit(payload) {
  const body = { ...captureContext(), ...(payload || {}) };
  try {
    fetch(`${BASE}/api/track/visit`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), keepalive: true, credentials: 'include',
    }).catch(() => {});
  } catch { /* noop */ }
  try {
    window.dataLayer = window.dataLayer || [];
    window.dataLayer.push({ event: `lex_${body.event || 'pageview'}`, ...body });
    if (typeof window.gtag === 'function') window.gtag('event', body.event || 'pageview', body);
  } catch { /* noop */ }
}

/**
 * Redirect the browser to PayU's hosted checkout by auto-POSTing the signed
 * form fields returned by /api/subscription/checkout.
 */
export function submitToPayU(checkout_url, fields) {
  const form = document.createElement('form');
  form.method = 'POST';
  form.action = checkout_url;
  form.style.display = 'none';
  Object.entries(fields || {}).forEach(([k, v]) => {
    const input = document.createElement('input');
    input.type = 'hidden';
    input.name = k;
    input.value = v == null ? '' : String(v);
    form.appendChild(input);
  });
  document.body.appendChild(form);
  form.submit();
}
