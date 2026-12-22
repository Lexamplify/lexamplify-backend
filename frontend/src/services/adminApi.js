// Admin portal API client. Auth cookies + CSRF header are injected automatically
// by the global fetch patch (utils/authFetch.js) for any /api/ path — so these
// are thin wrappers. Each throws Error(message) on a non-2xx response.
const BASE = import.meta.env.VITE_API_BASE_URL || '';

async function j(res) {
  let d = {};
  try { d = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw new Error(d.message || d.error || `Request failed (${res.status})`);
  return d;
}
const jsonPost = (url, body, method = 'POST') => fetch(`${BASE}${url}`, {
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
}).then(j);

export const listUsers = (params = {}) => {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  return fetch(`${BASE}/api/admin/users${qs ? `?${qs}` : ''}`).then(j);
};
export const getUser        = (id)        => fetch(`${BASE}/api/admin/users/${id}`).then(j);
export const editUser       = (id, body)  => jsonPost(`/api/admin/users/${id}`, body, 'PATCH');
export const setUserStatus  = (id, body)  => jsonPost(`/api/admin/users/${id}/status`, body);
export const revokeSessions = (id)        => jsonPost(`/api/admin/users/${id}/revoke-sessions`, {});
export const setUserPlan    = (id, body)  => jsonPost(`/api/admin/users/${id}/plan`, body);
export const impersonate    = (id)        => jsonPost(`/api/admin/users/${id}/impersonate`, {});
export const stopImpersonation = ()       => jsonPost(`/api/admin/stop-impersonation`, {});
export const getAnalytics   = ()          => fetch(`${BASE}/api/admin/analytics`).then(j);
export const getAudit       = (limit = 120) => fetch(`${BASE}/api/admin/audit?limit=${limit}`).then(j);
export const getAiUsage     = (days = 30) => fetch(`${BASE}/api/admin/ai-usage?days=${days}`).then(j);
export const getSystemStatus = ()         => fetch(`${BASE}/api/status`).then(j);

// ── Referral suite ──
export const getReferralOverview = (days = 90) => fetch(`${BASE}/api/admin/referrals/overview?days=${days}`).then(j);
export const listReferralsAdmin  = (params = {}) => {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  return fetch(`${BASE}/api/admin/referrals/list${qs ? `?${qs}` : ''}`).then(j);
};
export const getReferralConfig   = ()          => fetch(`${BASE}/api/admin/referrals/config`).then(j);
export const setReferralConfig   = (body)      => jsonPost('/api/admin/referrals/config', body);
export const getReferralPayouts  = ()          => fetch(`${BASE}/api/admin/referrals/payouts`).then(j);
export const setReferralPayout   = (id, status) => jsonPost(`/api/admin/referrals/payouts/${id}`, { status });
export const markReferralPaid    = (body)      => jsonPost('/api/admin/referrals/mark-paid', body);
export const clawbackReferral    = (body)      => jsonPost('/api/admin/referrals/clawback', body);
