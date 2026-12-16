// User identity for presence + collaboration cursors.
// Derived from the authenticated user (set via setIdentityFromUser once /me
// resolves). Falls back to a neutral "You" identity — never an invented
// lawyer name — so presence/cursors show the real person, not demo data.

const KEY = 'lx-collab-identity-v1';

const PALETTE = ['#2563C9', '#0E7C66', '#B45309', '#9333EA', '#DC2626', '#0891B2', '#CA8A04', '#DB2777'];

// Deterministic colour from a stable id, so the same user always gets the same
// cursor colour across sessions and devices.
function colorFor(seed) {
  const s = String(seed || '');
  let h = 0;
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

export function getIdentity() {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) return JSON.parse(raw);
  } catch { /* ignore */ }
  // Neutral fallback until the real user is known — no fake names.
  const id = { id: 'anon', name: 'You', color: PALETTE[0], anon: true };
  try { localStorage.setItem(KEY, JSON.stringify(id)); } catch { /* ignore */ }
  return id;
}

// Call this once the authenticated user is loaded so presence shows the real
// person. Stores a stable id + real name + deterministic colour.
export function setIdentityFromUser(user) {
  if (!user) return getIdentity();
  const uid = user.id ?? user.user_id ?? user.email ?? 'me';
  const name = (user.name || user.full_name || user.fullName || user.email || 'You').trim();
  const next = { id: `u_${uid}`, name, color: colorFor(uid), anon: false };
  try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* ignore */ }
  return next;
}

export function setIdentity(patch) {
  const next = { ...getIdentity(), ...patch };
  try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* ignore */ }
  return next;
}

export function initials(name = '') {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase() || '').join('') || '?';
}

export { PALETTE };
