import { useState, useEffect, useCallback, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useLocation } from 'react-router-dom';
import * as Ic from '../icons.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { useSettings } from '../store/useSettings.js';
import Modal from '../components/Modal.jsx';
import { OPEN_EVENT as COOKIE_PREFS_EVENT, getCookieConsent } from '../components/CookieConsent.jsx';
// Reuse the Matters section's team-modal CSS (modal-overlay, modal-box,
// form-group, form-input, btn-org, …) so the Add-member modal looks the
// same as the NewTeamModal the user asked us to match.
import '../components/organization/organization.css';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

function csrf() {
  const m = document.cookie.match(/(?:^|;\s*)csrf_access_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}

const TABS = ['Profile', 'Chambers', 'Team', 'Court holidays', 'AI usage', 'Billing', 'Notifications', 'Contract checklist', 'Integrations', 'Security', 'Appearance'];

function Row({ label, hint, children }) {
  return (
    <div className="lx-between lx-set-row" style={{ padding: '18px 0', borderBottom: '1px solid var(--rule)', gap: 24, alignItems: 'flex-start' }}>
      <div className="lx-set-row__label" style={{ maxWidth: 300 }}>
        <div style={{ fontWeight: 600, color: 'var(--ink)', fontSize: 14.5 }}>{label}</div>
        {hint && <div className="lx-muted" style={{ marginTop: 3, lineHeight: 1.5 }}>{hint}</div>}
      </div>
      <div className="lx-set-row__value" style={{ flex: 1, maxWidth: 380 }}>{children}</div>
    </div>
  );
}
const field = { width: '100%', height: 44, border: '1px solid var(--rule)', borderRadius: 10, padding: '0 14px', fontFamily: 'var(--font-sans)', fontSize: 14, color: 'var(--ink)', background: 'var(--bg-card)', outline: 'none' };
const fieldRO = { ...field, background: 'var(--bg-soft, var(--bg-card))', color: 'var(--ink-soft)', opacity: .85 };
function Toggle({ on = true, disabled = false }) {
  const [v, setV] = useState(on);
  return <button disabled={disabled} onClick={() => { if (!disabled) setV(!v); }} style={{ width: 44, height: 26, borderRadius: 999, border: 0, background: v ? 'var(--accent)' : 'var(--rule)', position: 'relative', transition: 'background .2s', opacity: disabled ? 0.5 : 1, cursor: disabled ? 'not-allowed' : 'pointer' }}>
    <span style={{ position: 'absolute', top: 3, left: v ? 21 : 3, width: 20, height: 20, borderRadius: '50%', background: 'var(--paper)', transition: 'left .2s', boxShadow: '0 1px 3px rgba(20,28,43,.25)' }} /></button>;
}

// Segmented control that reads/writes the shared useSettings store so
// appearance choices actually drive the live theme (same store Theme Studio uses).
function Seg({ options, value, onChange }) {
  return (
    <div className="lx-row" style={{ gap: 8 }}>
      {options.map(([id, name]) => {
        const on = value === id;
        return (
          <button key={id} className="lx-btn lx-btn--sm" onClick={() => onChange(id)}
            style={on
              ? { background: 'var(--ink)', color: 'var(--paper)' }
              : { background: 'transparent', border: '1px solid var(--rule)', color: 'var(--ink-soft)' }}>
            {name}
          </button>
        );
      })}
    </div>
  );
}

// Integration descriptions are static product information (not user data).
const INTEGRATIONS = [
  ['eCourts', 'Live case sync from eCourts'],
  ['Google Drive', 'Save drafts to Drive'],
  ['Outlook Calendar', 'Push hearings to your calendar'],
  ['WhatsApp', 'Hearing reminders on WhatsApp'],
];

export default function Settings() {
  // Allow deep-linking to a specific tab via the URL hash — e.g.
  // /settings#team opens the Team tab directly. Falls back to Profile.
  const _initialTab = (() => {
    const h = (typeof window !== 'undefined' ? window.location.hash : '').replace(/^#/, '').toLowerCase();
    const match = TABS.find((t) => t.toLowerCase().replace(/\s+/g, '') === h.replace(/\s+/g, ''));
    return match || 'Profile';
  })();
  const [tab, setTab] = useState(_initialTab);
  const location = useLocation();
  useEffect(() => {
    const h = location.hash.replace(/^#/, '').toLowerCase();
    if (!h) return;
    const match = TABS.find((t) => t.toLowerCase().replace(/\s+/g, '') === h.replace(/\s+/g, ''));
    if (match) setTab(match);
  }, [location.hash]);
  const { user, logout } = useAuth();
  const s = useSettings();

  // ── Account (GET /api/auth/me, falling back to the signed-in user) ──
  const [me, setMe] = useState(null);
  const [loadingMe, setLoadingMe] = useState(true);
  const [meErr, setMeErr] = useState('');
  // Practice membership (GET /api/practice/me) — firm + LPMS role for this user
  const [practice, setPractice] = useState(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/auth/me`, { credentials: 'include' });
        if (!res.ok) {
          if (alive) setMeErr(res.status === 401 ? 'Your session has expired. Please sign in again.' : 'Could not load your account.');
          return;
        }
        const data = await res.json().catch(() => ({}));
        if (alive) setMe(data.user || data || null);
      } catch {
        if (alive) setMeErr('Could not reach the server.');
      } finally {
        if (alive) setLoadingMe(false);
      }
    })();
    // Load LPMS membership in parallel — may 404 or 403 for users not in a firm; that's fine.
    (async () => {
      try {
        const r = await fetch(`${API_BASE}/api/practice/me`, { credentials: 'include' });
        if (r.ok) {
          const d = await r.json().catch(() => null);
          if (alive && d) setPractice(d);
        }
      } catch { /* no practice yet — leave null */ }
    })();
    return () => { alive = false; };
  }, []);

  const acct = me || user || null;
  const acctName = (acct?.name || acct?.full_name || '').trim();
  const acctEmail = acct?.email || '';
  const acctRole = acct?.role || '';
  const acctPhone = acct?.phone || '';
  const monogram = (acctName || acctEmail || 'L').trim().charAt(0).toUpperCase();
  const memberSince = acct?.created_at
    ? new Date(acct.created_at).toLocaleDateString('en-IN', { year: 'numeric', month: 'short' })
    : null;
  // Practice-level info
  const firmName = practice?.firm?.name || '';
  const lpmsRoleLabel = practice?.member?.role_label || (practice?.member?.role ? practice.member.role : '');
  const joinedAt = practice?.member?.created_at
    ? new Date(practice.member.created_at).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
    : null;

  // ── Change password (POST /api/auth/change-password) ──
  const [cur, setCur] = useState('');
  const [npw, setNpw] = useState('');
  const [cpw, setCpw] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [pwMsg, setPwMsg] = useState(null); // { ok, text }

  const changePassword = async (e) => {
    e.preventDefault();
    setPwMsg(null);
    if (!cur || !npw) { setPwMsg({ ok: false, text: 'Fill in your current and new password.' }); return; }
    if (npw.length < 8) { setPwMsg({ ok: false, text: 'New password must be at least 8 characters.' }); return; }
    if (npw !== cpw) { setPwMsg({ ok: false, text: 'New password and confirmation do not match.' }); return; }
    setPwBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/change-password`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify({ current_password: cur, new_password: npw }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 401) throw new Error('Your session has expired. Please sign in again.');
        throw new Error(data.error || 'Could not change your password.');
      }
      setPwMsg({ ok: true, text: 'Password changed successfully.' });
      setCur(''); setNpw(''); setCpw('');
    } catch (e2) {
      setPwMsg({ ok: false, text: e2.message || 'Something went wrong.' });
    } finally {
      setPwBusy(false);
    }
  };

  return (
    <div className="lx-page lx-rise" style={{ maxWidth: 940 }}>
      <div className="ph">
        <span className="ph__eyebrow">Account</span>
        <h1 className="ph__title">Settings</h1>
        <p className="ph__sub">Manage your profile, chambers and how Lexamplify works for you.</p>
      </div>

      <div className="tabs" style={{ marginBottom: 24 }}>
        {TABS.map((t) => <button key={t} className={tab === t ? 'is-on' : ''} data-tour={`settings-tab-${t.toLowerCase().replace(/\s+/g, '-')}`} onClick={() => setTab(t)}>{t}</button>)}
      </div>

      <div className="lx-card lx-card--pad">
        {tab === 'Profile' && (<>
          {meErr && <div className="lx-badge lx-badge--risk" style={{ marginBottom: 6 }}>{meErr}</div>}
          <Row label="Full name" hint="As it appears on drafts and filings.">
            <input style={fieldRO} value={loadingMe ? 'Loading…' : (acctName || '—')} readOnly />
          </Row>
          <Row label="Email" hint="Your sign-in ID.">
            <input style={fieldRO} value={loadingMe ? 'Loading…' : (acctEmail || '—')} readOnly />
          </Row>
          <Row label="Role" hint="Your access level in this workspace.">
            <span className="lx-badge">{loadingMe ? '…' : (lpmsRoleLabel || acctRole || 'Lawyer')}</span>
          </Row>
          {firmName && (
            <Row label="Practice" hint="The firm or chambers you belong to.">
              <div className="lx-row" style={{ gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
                <span style={{ fontFamily: 'var(--font-serif)', fontSize: 16, color: 'var(--ink)' }}>{firmName}</span>
                {joinedAt && <span className="lx-muted" style={{ fontSize: 12.5 }}>· Joined {joinedAt}</span>}
              </div>
            </Row>
          )}
          {acctPhone && (
            <Row label="Phone"><input style={fieldRO} value={acctPhone} readOnly /></Row>
          )}
          <Row label="Member since" hint="When your account was created.">
            <span className="lx-badge">{memberSince || '—'}</span>
          </Row>
          <div className="lx-row" style={{ gap: 10, marginTop: 24 }}>
            <button className="lx-btn lx-btn--ghost" onClick={() => logout()}><Ic.Arrow size={15} /> Sign out</button>
          </div>
        </>)}

        {tab === 'Chambers' && (<>
          {!firmName ? (
            <div className="lx-empty" style={{ padding: '28px 0' }}>
              <div className="lx-empty__ico"><Ic.Scale size={22} /></div>
              <h4>No practice yet</h4>
              <p>Head to Matters to set up your practice. Chambers details appear here once it exists.</p>
            </div>
          ) : (
            <>
              <Row label="Practice name" hint={practice?.member?.role === 'senior' ? 'Rename this from the Matters page (click the pencil next to the name).' : 'Only a Senior Advocate can rename the practice.'}>
                <input style={fieldRO} value={firmName} readOnly />
              </Row>
              <Row label="Your role" hint="Decides what you can see and do in the practice.">
                <span className="lx-badge">{lpmsRoleLabel || '—'}</span>
              </Row>
              {joinedAt && (
                <Row label="You joined" hint="When you were added to this practice.">
                  <span className="lx-badge">{joinedAt}</span>
                </Row>
              )}
            </>
          )}
        </>)}

        {tab === 'Team' && <TeamSection />}

        {tab === 'Court holidays' && <CourtHolidaysSection />}

        {tab === 'AI usage' && <UsageSection />}

        {tab === 'Billing' && <BillingSection user={user} />}

        {tab === 'Notifications' && (<>
          <EmailAlertSettings />
          {/* These per-category toggles aren't wired to a backend yet — the only
              persisted notification preference is Email alerts above. Shown here as
              a roadmap, disabled so they don't pretend to save. */}
          {[['Hearing reminders', 'The evening before and morning of a hearing'], ['Limitation alerts', 'When a deadline is within 7 days'], ['Draft ready', 'When the AI finishes a draft'], ['Weekly digest', 'A Monday summary of your week']].map(([l, h], i) => (
            <Row key={i} label={l} hint={h}>
              <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: 10 }}>
                <span className="lx-badge lx-badge--muted">Coming soon</span>
                <Toggle on={i < 3} disabled />
              </div>
            </Row>
          ))}
        </>)}

        {tab === 'Contract checklist' && <ContractChecklistSection />}

        {tab === 'Integrations' && (<>
          <div className="lx-list">
            {/* These integrations aren't built yet — the Connect buttons are
                disabled with a "Coming soon" badge rather than wiring a dead control. */}
            {INTEGRATIONS.map(([n, d], i) => (
              <div className="lx-item" key={i}><div className="lx-item__ico"><Ic.Sliders size={16} /></div>
                <div className="lx-item__body"><div className="lx-item__title" style={{ fontFamily: 'var(--font-sans)', fontWeight: 600, fontSize: 14.5 }}>{n}</div><div className="lx-item__meta">{d}</div></div>
                <span className="lx-badge lx-badge--muted">Coming soon</span>
                <button className="lx-btn lx-btn--ghost lx-btn--sm" disabled style={{ opacity: 0.55, cursor: 'not-allowed' }}>Connect</button></div>
            ))}
          </div>
        </>)}

        {tab === 'Security' && (<>
          <form onSubmit={changePassword}>
            <Row label="Current password" hint="Required to confirm the change.">
              <input style={field} type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
            </Row>
            <Row label="New password" hint="At least 8 characters.">
              <input style={field} type="password" autoComplete="new-password" value={npw} onChange={(e) => setNpw(e.target.value)} />
            </Row>
            <Row label="Confirm new password">
              <input style={field} type="password" autoComplete="new-password" value={cpw} onChange={(e) => setCpw(e.target.value)} />
            </Row>
            <div className="lx-row" style={{ gap: 10, marginTop: 24, alignItems: 'center' }}>
              <button type="submit" className="lx-btn lx-btn--primary" disabled={pwBusy}>{pwBusy ? 'Updating…' : 'Update password'}</button>
              {pwMsg && <span className={`lx-badge ${pwMsg.ok ? 'lx-badge--ok' : 'lx-badge--risk'}`}>{pwMsg.ok && <Ic.Check size={12} />} {pwMsg.text}</span>}
            </div>
          </form>

          <div style={{ marginTop: 10 }}>
            <Row label="Data residency" hint="Where your matters are stored."><span className="lx-badge">India · AES-256</span></Row>
            <Row label="Model training" hint="Your data is never used to train models."><span className="lx-badge lx-badge--ok"><Ic.Check size={12} /> Excluded</span></Row>
            <CookiePreferencesRow />
          </div>
        </>)}

        {tab === 'Appearance' && (<>
          <Row label="Theme & accent" hint="Your current theme and layout. Adjust density, text size and motion below.">
            <span className="lx-badge">{s.theme} · {s.layout} layout</span>
          </Row>
          <Row label="Density" hint="Spacing of lists and tables.">
            <Seg options={[['comfortable', 'Comfortable'], ['compact', 'Compact']]} value={s.density} onChange={(v) => s.update({ density: v })} />
          </Row>
          <Row label="Text size" hint="Base reading size across the app.">
            <Seg options={[['sm', 'Small'], ['md', 'Medium'], ['lg', 'Large']]} value={s.text} onChange={(v) => s.update({ text: v })} />
          </Row>
          <Row label="Motion" hint="Reduce animations if you prefer.">
            <Seg options={[['full', 'Full'], ['reduced', 'Reduced']]} value={s.motion} onChange={(v) => s.update({ motion: v })} />
          </Row>
        </>)}
      </div>
    </div>
  );
}

/**
 * Cookie preferences re-opener. Lives in the Security tab. Shows the current
 * analytics choice and re-opens the consent banner's "Manage preferences" view
 * by dispatching the event CookieConsent listens for — no extra route needed.
 */
function CookiePreferencesRow() {
  const [consent, setConsent] = useState(() => getCookieConsent());
  // Refresh the summary whenever the window regains focus (the banner may have
  // been used since this tab was last read).
  useEffect(() => {
    const refresh = () => setConsent(getCookieConsent());
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, []);
  const summary = !consent
    ? 'Not set yet'
    : consent.analytics
      ? 'Analytics: on'
      : 'Analytics: off';
  return (
    <Row label="Cookie preferences" hint="Choose whether we may use non-essential analytics cookies. Strictly necessary cookies always stay on.">
      <div className="lx-row" style={{ gap: 10, alignItems: 'center', justifyContent: 'flex-end' }}>
        <span className="lx-badge lx-badge--muted">{summary}</span>
        <button
          type="button"
          className="lx-btn lx-btn--ghost lx-btn--sm"
          onClick={() => window.dispatchEvent(new Event(COOKIE_PREFS_EVENT))}
        >
          Manage cookies
        </button>
      </div>
    </Row>
  );
}

/**
 * Billing / plan section. Shows the current plan, what it includes, and live
 * usage against the tier limits. Plans are admin-assigned today (no payment
 * gateway yet), so the CTA routes to a contact/upgrade request rather than a
 * checkout. Data from GET /api/auth/plan (utils/plan_gate.usage_snapshot).
 */
const PLAN_META = {
  free: { name: 'Free', blurb: 'Get started — core practice tools for a solo advocate.' },
  pro:  { name: 'Pro',  blurb: 'For a busy solo or small team — generous limits, unlimited matters.' },
  firm: { name: 'Firm', blurb: 'For chambers — unlimited everything, your whole team.' },
};
const PLAN_ORDER = ['free', 'pro', 'firm'];

function BillingSection({ user }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    let alive = true;
    fetch(`${API_BASE}/api/auth/plan`)
      .then((r) => r.json())
      .then((d) => alive && setData(d))
      .catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
  }, []);

  const plan = (data?.plan || user?.plan || 'free');
  const planStatus = user?.plan_status && user.plan_status !== 'none' ? user.plan_status : null;
  const limits = data?.limits || {};
  const labels = data?.labels || {};
  const usage = data?.usage || {};
  const fmtLimit = (v) => (v == null ? 'Unlimited' : v);

  const contact = () => { window.location.href = 'mailto:hello@lexamplify.com?subject=LexAmplify%20plan%20upgrade'; };

  return (
    <div style={{ padding: '8px 0 24px' }}>
      {err && <div className="lx-muted" style={{ marginBottom: 12 }}>Couldn’t load plan details right now.</div>}

      {/* Current plan banner */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap',
                    border: '1px solid var(--rule)', borderRadius: 14, padding: '18px 20px', background: 'var(--bg-card, var(--paper))', marginBottom: 20 }}>
        <div>
          <div style={{ fontSize: 12, letterSpacing: '.06em', textTransform: 'uppercase', color: 'var(--muted)', fontWeight: 700 }}>Current plan</div>
          <div style={{ fontFamily: 'var(--font-serif)', fontSize: 26, fontWeight: 600, color: 'var(--ink)', lineHeight: 1.1, marginTop: 2 }}>
            {PLAN_META[plan]?.name || plan}
            {planStatus && <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--muted)', marginLeft: 10, textTransform: 'capitalize' }}>{planStatus}</span>}
          </div>
          <div className="lx-muted" style={{ marginTop: 4 }}>{PLAN_META[plan]?.blurb}</div>
        </div>
        {plan !== 'firm' && (
          <button className="btn-org" onClick={contact} style={{ whiteSpace: 'nowrap' }}>Upgrade plan</button>
        )}
      </div>

      {/* Usage meters */}
      {Object.keys(limits).length > 0 && (
        <div style={{ border: '1px solid var(--rule)', borderRadius: 14, padding: '18px 20px', marginBottom: 20 }}>
          <div style={{ fontWeight: 700, color: 'var(--ink)', fontSize: 14, marginBottom: 14 }}>What your plan includes</div>
          {Object.entries(limits).map(([key, cap]) => {
            const used = key === 'ai_actions_month' ? (usage.ai_actions_month || 0) : null;
            const pct = cap && used != null ? Math.min(100, Math.round((used / cap) * 100)) : null;
            return (
              <div key={key} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '9px 0', borderBottom: '1px solid var(--rule)' }}>
                <span style={{ fontSize: 13.5, color: 'var(--ink)', textTransform: 'capitalize' }}>{labels[key] || key}</span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  {used != null && cap != null && (
                    <span style={{ width: 90, height: 6, borderRadius: 999, background: 'var(--bg)', overflow: 'hidden', display: 'inline-block' }}>
                      <span style={{ display: 'block', height: '100%', width: `${pct}%`, background: pct >= 100 ? 'var(--risk)' : 'var(--accent)' }} />
                    </span>
                  )}
                  <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--ink)', minWidth: 70, textAlign: 'right' }}>
                    {used != null ? `${used} / ${fmtLimit(cap)}` : fmtLimit(cap)}
                  </span>
                </span>
              </div>
            );
          })}
          {data && !data.enforcement && (
            <div className="lx-muted" style={{ marginTop: 12, fontSize: 12 }}>
              Limits are shown for reference — they aren’t being enforced on your account yet.
            </div>
          )}
        </div>
      )}

      {/* Plan comparison cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
        {PLAN_ORDER.map((p) => (
          <div key={p} style={{ border: `1px solid ${p === plan ? 'var(--accent)' : 'var(--rule)'}`, borderRadius: 14, padding: 18,
                                 background: p === plan ? 'rgba(37,99,201,.04)' : 'var(--paper)' }}>
            <div style={{ fontWeight: 700, color: 'var(--ink)', display: 'flex', alignItems: 'center', gap: 8 }}>
              {PLAN_META[p].name}
              {p === plan && <span style={{ fontSize: 10, fontWeight: 700, color: 'var(--accent)', background: 'rgba(37,99,201,.12)', padding: '2px 8px', borderRadius: 999 }}>CURRENT</span>}
            </div>
            <div className="lx-muted" style={{ marginTop: 6, fontSize: 12.5, lineHeight: 1.5, minHeight: 52 }}>{PLAN_META[p].blurb}</div>
            {p !== plan && (
              <button className="btn-org btn-org--ghost" onClick={contact} style={{ marginTop: 10, width: '100%', fontSize: 13 }}>
                {PLAN_ORDER.indexOf(p) > PLAN_ORDER.indexOf(plan) ? `Upgrade to ${PLAN_META[p].name}` : `Switch to ${PLAN_META[p].name}`}
              </button>
            )}
          </div>
        ))}
      </div>

      <div className="lx-muted" style={{ marginTop: 16, fontSize: 12.5 }}>
        Plans are set up by our team — tell us which one you’d like at <a href="mailto:hello@lexamplify.com" style={{ color: 'var(--accent)' }}>hello@lexamplify.com</a> and we’ll switch you over.
      </div>
    </div>
  );
}

/**
 * Contract checklist section — pipeline item 3. Shows the baked-in
 * general checklist (read-only) and the firm's master checklist
 * (editable by Senior Advocates). Both feed the Contract Analyzer's
 * missing_protections output on every scan.
 */
/** Court holidays for the firm.
 *
 * The practice module already warns when a hearing lands on a court holiday
 * (holiday_warnings in routes/lpms_common.py reads lpms_events where
 * kind='holiday'), and the daily cause list shows one. But the only writers
 * were POST /events and POST /events/holidays/fixed, which nothing called - so
 * no holiday could ever be entered and in practice only the weekend check could
 * fire. This is that missing front door.
 *
 * Adding and removing holidays is Senior Advocate only on the server
 * (perm add_holidays). Rather than guess at the role here, the server's own
 * refusal is shown, which says exactly who may do it.
 */
function CourtHolidaysSection() {
  const thisYear = new Date().getFullYear();
  const [year, setYear] = useState(thisYear);
  const [items, setItems] = useState(null); // null = loading
  const [err, setErr] = useState('');
  const [ok, setOk] = useState('');
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState({ start_date: '', title: '' });

  const load = useCallback(async (y) => {
    setItems(null); setErr('');
    try {
      // There is no events listing endpoint; the unified calendar feed carries
      // them, so holidays are read from there and filtered by kind.
      const r = await fetch(`${API_BASE}/api/practice/calendar?from=${y}-01-01&to=${y}-12-31`, { credentials: 'include' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || d.error || 'Could not load the calendar.');
      const seen = new Set();
      const hol = (d.items || [])
        .filter((i) => i.type === 'holiday')
        // A multi-day event is repeated once per day by the feed; one row each.
        .filter((i) => (seen.has(i.id) ? false : seen.add(i.id)))
        .sort((a, b) => String(a.date).localeCompare(String(b.date)));
      setItems(hol);
    } catch (e) {
      setErr(e.message);
      setItems([]);
    }
  }, []);

  useEffect(() => { load(year); }, [year, load]);

  const post = async (path, body) => {
    const r = await fetch(`${API_BASE}/api/practice${path}`, {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
      body: JSON.stringify(body),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.message || d.error || 'That did not work.');
    return d;
  };

  const addFixed = async () => {
    setBusy(true); setErr(''); setOk('');
    try {
      const d = await post('/events/holidays/fixed', { year });
      setOk(d.added
        ? `Added ${d.added} national holiday${d.added === 1 ? '' : 's'} for ${year}.`
        : `The national holidays for ${year} were already on the calendar.`);
      await load(year);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const addOne = async () => {
    if (!draft.start_date || !draft.title.trim()) {
      setErr('Give the holiday a date and a name.');
      return;
    }
    setBusy(true); setErr(''); setOk('');
    try {
      await post('/events', { kind: 'holiday', title: draft.title.trim(), start_date: draft.start_date });
      setDraft({ start_date: '', title: '' });
      setOk('Holiday added.');
      await load(year);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const remove = async (id, title) => {
    setBusy(true); setErr(''); setOk('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/events/${id}`, {
        method: 'DELETE', credentials: 'include',
        headers: { 'X-CSRF-TOKEN': csrf() },
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || d.error || 'Could not remove it.');
      setOk(`Removed ${title}.`);
      await load(year);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  return (
    <>
      <div className="lx-card lx-card--pad">
        <h3 style={{ margin: '0 0 6px', fontFamily: 'var(--font-serif)', fontSize: 19 }}>Court holidays</h3>
        <p className="lx-muted" style={{ margin: '0 0 18px', fontSize: 14, lineHeight: 1.6, maxWidth: '62ch' }}>
          Hearing dates are checked against this list. Until a holiday is entered here the
          only warning the practice module can give is for a Saturday or Sunday, so a date
          fixed on a gazetted holiday passes without comment.
        </p>

        {err && <div role="alert" style={{ marginBottom: 12, color: 'var(--risk)', fontSize: 13 }}>{err}</div>}
        {ok && <div style={{ marginBottom: 12, color: 'var(--accent-success)', fontSize: 13 }}>{ok}</div>}

        <div className="lx-row" style={{ gap: 14, alignItems: 'flex-end' }}>
          <div style={{ width: 140 }}>
            <label className="lbl">Year</label>
            <select className="inp" value={year} onChange={(e) => setYear(Number(e.target.value))}>
              {[thisYear - 1, thisYear, thisYear + 1].map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
          </div>
          <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={addFixed} disabled={busy}>
            Add the fixed national holidays
          </button>
        </div>
        <p className="lx-muted" style={{ fontSize: 12.5, marginTop: 8 }}>
          Republic Day, Dr. Ambedkar Jayanti, Independence Day, Gandhi Jayanti and Christmas Day.
          Everything else — Holi, Diwali, Eid, and your High Court&rsquo;s own vacation — moves
          each year and has to be entered below.
        </p>
      </div>

      <div className="lx-card lx-card--pad" style={{ marginTop: 18 }}>
        <h4 style={{ margin: '0 0 14px', fontSize: 13, letterSpacing: '.14em', textTransform: 'uppercase', color: 'var(--muted)' }}>
          Add a holiday
        </h4>
        <div className="lx-row" style={{ gap: 14, alignItems: 'flex-end' }}>
          <div style={{ width: 180 }}>
            <label className="lbl">Date</label>
            <input className="inp" type="date" value={draft.start_date}
              min={`${year}-01-01`} max={`${year}-12-31`}
              onChange={(e) => setDraft((s2) => ({ ...s2, start_date: e.target.value }))} />
          </div>
          <div style={{ flex: 1 }}>
            <label className="lbl">Name</label>
            <input className="inp" value={draft.title} placeholder="Diwali, Court vacation…"
              onChange={(e) => setDraft((s2) => ({ ...s2, title: e.target.value }))} />
          </div>
          <button className="lx-btn lx-btn--primary lx-btn--sm" onClick={addOne} disabled={busy}>Add</button>
        </div>
      </div>

      <div className="lx-card lx-card--pad" style={{ marginTop: 18 }}>
        <h4 style={{ margin: '0 0 14px', fontSize: 13, letterSpacing: '.14em', textTransform: 'uppercase', color: 'var(--muted)' }}>
          On the calendar for {year}
        </h4>
        {items === null ? (
          <div className="lx-empty"><p>Loading…</p></div>
        ) : items.length === 0 ? (
          <div className="lx-empty">
            <p>No court holidays entered for {year}.</p>
          </div>
        ) : (
          <div className="lx-list">
            {items.map((h) => (
              <div className="lx-item" key={h.id}>
                <div style={{ width: 104, flexShrink: 0, fontFamily: 'var(--font-serif)', fontWeight: 600, fontSize: 14, color: 'var(--ink)' }}>
                  {new Date(`${h.date}T00:00:00`).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })}
                </div>
                <div className="lx-item__body">
                  <div className="lx-item__title" style={{ fontSize: 15 }}>{h.title}</div>
                </div>
                <button className="lx-btn lx-btn--ghost lx-btn--sm" disabled={busy}
                  onClick={() => remove(h.id, h.title)}>Remove</button>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}


function ContractChecklistSection() {
  const [general, setGeneral] = useState(null);  // null = loading
  const [master, setMaster] = useState('');
  const [initialMaster, setInitialMaster] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState('');
  const [ok, setOk] = useState('');
  const [roleBlocked, setRoleBlocked] = useState(false);
  const [noFirm, setNoFirm] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [g, m] = await Promise.all([
          fetch(`${import.meta.env.VITE_API_BASE_URL || ''}/api/contract/checklist/general`, { credentials: 'include' }),
          fetch(`${import.meta.env.VITE_API_BASE_URL || ''}/api/contract/checklist/master`, { credentials: 'include' }),
        ]);
        const gj = await g.json().catch(() => ({ items: [] }));
        const mj = await m.json().catch(() => ({ body: '' }));
        if (cancelled) return;
        setGeneral(Array.isArray(gj.items) ? gj.items : []);
        setMaster(mj.body || '');
        setInitialMaster(mj.body || '');
        if (mj.firm_id == null) setNoFirm(true);
      } catch (e) {
        if (!cancelled) setErr('Could not load the checklists. Check your connection.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const save = async () => {
    setErr(''); setOk('');
    setSaving(true);
    try {
      const r = await fetch(`${import.meta.env.VITE_API_BASE_URL || ''}/api/contract/checklist/master`, {
        method: 'PUT', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': (document.cookie.match(/(?:^|;\s*)csrf_access_token=([^;]+)/) || [,''])[1] },
        body: JSON.stringify({ body: master }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (j.code === 'ROLE_FORBIDDEN') setRoleBlocked(true);
        throw new Error(j.message || `Save failed (HTTP ${r.status}).`);
      }
      setInitialMaster(master);
      setOk('Master checklist saved. New analyses pick it up immediately.');
    } catch (e) {
      setErr(e.message || 'Could not save.');
    } finally {
      setSaving(false);
    }
  };

  const changed = master !== initialMaster;

  // Warn before browser tab/window close with unsaved checklist edits.
  useEffect(() => {
    const guard = (e) => {
      if (!changed) return;
      e.preventDefault();
      e.returnValue = 'You have unsaved changes. Are you sure you want to leave?';
    };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [changed]);

  if (loading) return <div className="lx-muted" style={{ padding: '20px 0' }}>Loading checklists…</div>;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <div>
        <h3 className="lx-section-head__title" style={{ fontSize: 17, marginBottom: 6 }}>Firm master checklist</h3>
        <p className="lx-muted" style={{ fontSize: 13, lineHeight: 1.6, margin: 0 }}>
          Your firm's own clause rules — anything specific to how your chambers reviews contracts. The AI treats these
          as <b>highest priority</b> above the general checklist on every analysis. Only a Senior Advocate can edit this.
        </p>
        {noFirm && (
          <div className="lx-muted" style={{ fontSize: 13, marginTop: 10, padding: 10, background: 'var(--paper-2)', borderRadius: 8 }}>
            You're not on a firm roster yet. Set up your practice from Matters, then come back here.
          </div>
        )}
        {!noFirm && (
          <>
            <textarea
              value={master}
              onChange={(e) => setMaster(e.target.value)}
              placeholder={'E.g.\n- Indemnity cap always ≤ 100% of contract value.\n- Arbitration seat must be Mumbai or Delhi.\n- Reject any clause that waives Section 73 ICA damages.\n- Payment terms: net 30 days maximum.\n…'}
              rows={10}
              disabled={saving || roleBlocked}
              style={{
                width: '100%', marginTop: 10, padding: '12px 14px', borderRadius: 10,
                border: '1px solid var(--rule)', background: 'var(--paper)', color: 'var(--ink)',
                fontFamily: 'inherit', fontSize: 13.5, lineHeight: 1.55, resize: 'vertical',
              }}
            />
            {err && <div style={{ marginTop: 10, color: 'var(--risk)', fontSize: 13 }}>{err}</div>}
            {ok && <div style={{ marginTop: 10, color: 'var(--ok, #1F9D6B)', fontSize: 13 }}>{ok}</div>}
            <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
              <button className="lx-btn lx-btn--primary" onClick={save} disabled={!changed || saving || roleBlocked}>
                {saving ? 'Saving…' : 'Save firm checklist'}
              </button>
              {changed && (
                <button className="lx-btn lx-btn--ghost" onClick={() => setMaster(initialMaster)} disabled={saving}>Revert</button>
              )}
            </div>
            <p className="lx-muted" style={{ fontSize: 11, marginTop: 8 }}>{(master || '').length} / 12,000 chars</p>
          </>
        )}
      </div>

      <hr className="lx-rule" style={{ margin: '8px 0' }} />

      <div>
        <h3 className="lx-section-head__title" style={{ fontSize: 17, marginBottom: 6 }}>General checklist (built-in)</h3>
        <p className="lx-muted" style={{ fontSize: 13, lineHeight: 1.6, margin: '0 0 12px' }}>
          The baseline Indian commercial contract review checklist. The AI checks every contract against these items
          and flags any that are missing in the <b>Missing standard clauses</b> section of the analysis.
          Read-only — your firm master checklist above overrides these.
        </p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {(general || []).map((item, i) => (
            <div key={i} style={{
              padding: '10px 14px', background: 'var(--paper-2)', border: '1px solid var(--rule)',
              borderRadius: 8,
            }}>
              <div style={{ fontSize: 13.5, color: 'var(--ink)', fontWeight: 500 }}>
                {i + 1}. {item.title}
              </div>
              <div style={{ fontSize: 12.5, color: 'var(--muted)', marginTop: 2, lineHeight: 1.5 }}>
                {item.description}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * Email alert settings — persisted via /api/settings/notifications.
 * Lets the user add an email + toggle alerts on/off. SMTP delivery requires
 * backend/.env SMTP_* credentials; without them, the backend logs the attempt.
 */
function EmailAlertSettings() {
  const [email, setEmail] = useState('');
  const [enabled, setEnabled] = useState(false);
  const [status, setStatus] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    fetch(`${API_BASE}/api/settings/notifications`, { credentials: 'include' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) {
          setEmail(d.alert_email || '');
          setEnabled(!!d.email_alerts_enabled);
        }
      })
      .catch(() => {});
  }, []);

  const save = async () => {
    setSaving(true);
    setStatus('');
    try {
      const r = await fetch(`${API_BASE}/api/settings/notifications`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        credentials: 'include',
        body: JSON.stringify({ email_alerts_enabled: enabled, alert_email: email }),
      });
      setStatus(r.ok ? 'saved' : 'failed');
    } catch {
      setStatus('failed');
    } finally {
      setSaving(false);
      setTimeout(() => setStatus(''), 3000);
    }
  };

  return (
    <>
      <Row label="Email alerts" hint="Send IP renewal alerts and critical notifications to this address. Email delivery requires SMTP configuration by your administrator.">
        <div className="lx-stack" style={{ gap: 10 }}>
          <div className="lx-row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 13, color: 'var(--ink-soft)' }}>Enable email alerts</span>
            <button
              type="button"
              onClick={() => setEnabled((v) => !v)}
              style={{
                width: 44, height: 26, borderRadius: 999, border: 0,
                background: enabled ? 'var(--accent)' : 'var(--rule)',
                position: 'relative', cursor: 'pointer', transition: 'background .2s',
              }}
            >
              <span style={{
                position: 'absolute', top: 3, left: enabled ? 21 : 3,
                width: 20, height: 20, borderRadius: '50%', background: 'var(--paper)',
                transition: 'left .2s', boxShadow: '0 1px 3px rgba(20,28,43,.25)',
              }} />
            </button>
          </div>
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            disabled={!enabled}
            placeholder="you@example.com"
            style={{ ...field, opacity: enabled ? 1 : 0.6 }}
          />
          <div className="lx-row" style={{ gap: 10, alignItems: 'center' }}>
            <button className="lx-btn lx-btn--primary lx-btn--sm" onClick={save} disabled={saving}>
              {saving ? 'Saving…' : 'Save'}
            </button>
            {status === 'saved' && <span style={{ fontSize: 12.5, color: 'var(--ok, #1F9D6B)' }}>✓ Saved</span>}
            {status === 'failed' && <span style={{ fontSize: 12.5, color: 'var(--risk, #D64545)' }}>Failed to save</span>}
          </div>
        </div>
      </Row>
    </>
  );
}

/* ──────────────────────────────────────────────────────────────────────────────
 * TEAM SECTION  — ported from legacy /practice Team.jsx
 *   Fetches your firm's members, lets a Senior Advocate add / edit / deactivate.
 *   Uses the merged LPMS backend endpoints under /api/practice.
 * ────────────────────────────────────────────────────────────────────────────── */

const ROLE_LABEL = { senior: 'Senior Advocate', junior: 'Junior Advocate', staff: 'Office Staff' };
const ROLE_HINT  = {
  senior: 'Sees every case, creates cases and accounts, runs all reports and settings.',
  junior: 'Records proceedings and notes on assigned cases, uploads documents.',
  staff:  'Appointments, client details, document filing and a few reports.',
};

// The three built-in tiers, used as the role-picker fallback until the firm's
// own named roles arrive from /api/practice/me (meta.roles). Custom roles have
// key `custom:<id>` and a `base_role`; their permissions follow that base tier.
const BASE_ROLE_OPTS = [
  { key: 'junior', label: ROLE_LABEL.junior, base_role: 'junior' },
  { key: 'senior', label: ROLE_LABEL.senior, base_role: 'senior' },
  { key: 'staff',  label: ROLE_LABEL.staff,  base_role: 'staff'  },
];
const rolesOrBase = (roles) => (Array.isArray(roles) && roles.length ? roles : BASE_ROLE_OPTS);
const roleHintFor = (roles, key) => {
  const o = (roles || []).find((r) => r.key === key);
  return ROLE_HINT[(o && o.base_role) || key] || '';
};
const TEAM_SORTS = { name: 'Name (A–Z)', role: 'Role', cases: 'Most active cases' };
function sortTeam(list, sort) {
  const by = [...list];
  if (sort === 'role') by.sort((a, b) => (a.role_label || a.role || '').localeCompare(b.role_label || b.role || '') || (a.name || '').localeCompare(b.name || ''));
  else if (sort === 'cases') by.sort((a, b) => (b.active_cases || 0) - (a.active_cases || 0) || (a.name || '').localeCompare(b.name || ''));
  else by.sort((a, b) => (a.name || a.email || '').localeCompare(b.name || b.email || ''));
  return by;
}

function TeamSection() {
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [edit, setEdit] = useState(null);         // member being edited
  const [canManage, setCanManage] = useState(false);
  const [firmReady, setFirmReady] = useState(true);
  const [roles, setRoles] = useState([]);         // meta.roles: base tiers + firm's custom roles
  const [showRoles, setShowRoles] = useState(false);
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [sort, setSort] = useState('name');
  const [view, setView] = useState('list');       // 'list' | 'analytics'

  const load = useCallback(async () => {
    setLoading(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/members`, { credentials: 'include' });
      if (r.status === 403) {
        const d = await r.json().catch(() => ({}));
        if (d.code === 'NO_FIRM') { setFirmReady(false); setMembers([]); return; }
        throw new Error(d.message || 'This action is not allowed.');
      }
      if (!r.ok) throw new Error('Could not load members.');
      const data = await r.json();
      setMembers(Array.isArray(data.members) ? data.members : []);
      // Fetch /practice/me to know if you're the Senior who can manage + the role list
      const me = await fetch(`${API_BASE}/api/practice/me`, { credentials: 'include' })
        .then((x) => (x.ok ? x.json() : null)).catch(() => null);
      setCanManage(me?.member?.role === 'senior');
      setRoles(Array.isArray(me?.meta?.roles) ? me.meta.roles : []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  if (!firmReady) {
    return (
      <div className="lx-empty" style={{ padding: '28px 0' }}>
        <div className="lx-empty__ico"><Ic.Users size={22} /></div>
        <h4>Set up your practice first</h4>
        <p>Create your practice from the Matters page to add team members.</p>
      </div>
    );
  }

  return (
    <>
      <div className="lx-between" style={{ padding: '4px 0 14px', alignItems: 'center' }}>
        <div className="lx-muted">
          {loading ? 'Loading…' : `${members.length} member${members.length === 1 ? '' : 's'}`}
        </div>
        {canManage && (
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ display: 'inline-flex', border: '1px solid var(--rule)', borderRadius: 8, overflow: 'hidden' }}>
              {[['list', 'List'], ['analytics', 'Analytics']].map(([k, lbl]) => (
                <button key={k} className="lx-btn lx-btn--sm"
                  onClick={() => setView(k)}
                  style={{ border: 0, borderRadius: 0, background: view === k ? 'var(--accent-soft)' : 'transparent',
                           color: view === k ? 'var(--accent-ink, var(--accent))' : 'var(--ink-soft, var(--muted))', fontWeight: 600 }}>
                  {lbl}
                </button>
              ))}
            </div>
            <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => setShowRoles(true)}>
              <Ic.Shield size={14} /> Manage roles
            </button>
            <button className="lx-btn lx-btn--primary lx-btn--sm" data-tour="add-member-btn" onClick={() => setShowAdd(true)}>
              <Ic.Plus size={14} /> Add member
            </button>
          </div>
        )}
      </div>

      {view === 'analytics' && canManage && <TeamAnalytics />}

      {view === 'list' && !loading && members.length > 0 && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 12 }}>
          <input
            className="inp"
            placeholder="Search name or email…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ flex: '1 1 180px', minWidth: 140, height: 38 }}
          />
          <select className="inp" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)} style={{ width: 'auto', height: 38 }}>
            <option value="">All roles</option>
            {rolesOrBase(roles).map((r) => (
              <option key={r.key} value={r.key}>{r.label}</option>
            ))}
          </select>
          <select className="inp" value={sort} onChange={(e) => setSort(e.target.value)} style={{ width: 'auto', height: 38 }}>
            {Object.entries(TEAM_SORTS).map(([k, v]) => (
              <option key={k} value={k}>{v}</option>
            ))}
          </select>
        </div>
      )}

      {err && <div role="alert" style={{ color: 'var(--risk)', fontSize: 13, marginBottom: 12 }}>{err}</div>}

      {view === 'list' && (
      <div className="lx-list">
        {loading ? (
          <div className="lx-empty"><p>Loading members…</p></div>
        ) : members.length === 0 ? (
          <div className="lx-empty"><p>No team members yet.</p></div>
        ) : (() => {
          const q = search.trim().toLowerCase();
          const shown = sortTeam(
            members.filter((m) => {
              if (roleFilter && (m.role_key || m.role) !== roleFilter) return false;
              if (q && !((m.name || '').toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q))) return false;
              return true;
            }),
            sort,
          );
          if (shown.length === 0) return <div className="lx-empty"><p>No members match your filter.</p></div>;
          return shown.map((mem) => {
          const initial = (mem.name || mem.email || 'A').trim().charAt(0).toUpperCase();
          return (
            <div className="lx-item" key={mem.id} style={{ padding: '14px 2px' }}>
              <div className="rail__avatar" style={{ width: 38, height: 38, flexShrink: 0 }}>{initial}</div>
              <div className="lx-item__body">
                <div className="lx-item__title" style={{ fontFamily: 'var(--font-sans)', fontWeight: 600, fontSize: 14.5 }}>
                  {mem.name || mem.email || 'Member'}
                </div>
                <div className="lx-item__meta">
                  {mem.email}
                  {typeof mem.active_cases === 'number' && mem.active_cases > 0 && (
                    <span style={{ marginLeft: 10, color: 'var(--muted)' }}>· {mem.active_cases} open case{mem.active_cases === 1 ? '' : 's'}</span>
                  )}
                </div>
              </div>
              <span className={`lx-badge ${mem.role === 'senior' ? 'lx-badge--ok' : 'lx-badge--muted'}`} style={{ minWidth: 110, justifyContent: 'center' }}>
                {mem.role_label || ROLE_LABEL[mem.role] || mem.role}
              </span>
              {!mem.active && <span className="lx-badge lx-badge--muted">Inactive</span>}
              {canManage && (
                <button
                  type="button"
                  className="lx-btn lx-btn--ghost lx-btn--sm"
                  style={{ padding: '4px 10px', fontSize: 11 }}
                  onClick={() => setEdit(mem)}
                >
                  Edit
                </button>
              )}
            </div>
          );
          });
        })()}
      </div>
      )}

      {view === 'list' && (
        <p className="lx-muted" style={{ marginTop: 14, fontSize: 13, lineHeight: 1.5 }}>
          Senior Advocates see every case. Juniors see only cases assigned to them, plus any case tagged with a team they're in. Staff see appointments and client contacts.
        </p>
      )}

      {/* Groups / teams within the practice — power the shared-case design.
          Tagging a case with a group lets every member of that group see it. */}
      {view === 'list' && <GroupsSection firmMembers={members} canManage={canManage} />}

      {showAdd && (
        <AddMemberModal
          roles={roles}
          onClose={() => setShowAdd(false)}
          onSaved={() => { setShowAdd(false); load(); window.dispatchEvent(new Event('lx:member-added')); }}
        />
      )}
      {edit && (
        <EditMemberModal
          member={edit}
          roles={roles}
          onClose={() => setEdit(null)}
          onSaved={() => { setEdit(null); load(); }}
        />
      )}
      {showRoles && (
        <RolesManager
          onClose={() => setShowRoles(false)}
          onChanged={() => load()}
        />
      )}
    </>
  );
}

/* ──────────────────────────────────────────────────────────────────────────────
 * TEAM ANALYTICS — per-member usage for whoever manages the team: case load,
 * recent activity (audit actions), and AI usage over a window. Sortable by any
 * column. Reads /api/practice/team-analytics (manage_team-gated server-side).
 * ────────────────────────────────────────────────────────────────────────────── */
function fmtLastSeen(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso.replace(' ', 'T')}Z`);
    const days = Math.floor((Date.now() - d.getTime()) / 86400000);
    if (days <= 0) return 'Today';
    if (days === 1) return 'Yesterday';
    if (days < 30) return `${days}d ago`;
    return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: '2-digit' });
  } catch { return '—'; }
}

function TeamAnalytics() {
  const [rows, setRows] = useState(null);
  const [days, setDays] = useState(30);
  const [aiOk, setAiOk] = useState(true);
  const [err, setErr] = useState('');
  const [sort, setSort] = useState({ key: 'open_cases', dir: 'desc' });

  useEffect(() => {
    let alive = true;
    (async () => {
      setErr('');
      try {
        const r = await fetch(`${API_BASE}/api/practice/team-analytics?days=${days}`, { credentials: 'include' });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.message || 'Could not load analytics.');
        if (!alive) return;
        setRows(Array.isArray(j.members) ? j.members : []);
        setAiOk(j.ai_available !== false);
      } catch (e) { if (alive) { setErr(e.message); setRows([]); } }
    })();
    return () => { alive = false; };
  }, [days]);

  const COLS = [
    { key: 'name', label: 'Member', num: false },
    { key: 'role_label', label: 'Role', num: false },
    { key: 'open_cases', label: 'Open', num: true, hint: 'Open cases' },
    { key: 'total_cases', label: 'Total', num: true, hint: 'Total cases' },
    { key: 'closed_cases', label: 'Closed', num: true, hint: 'Closed cases' },
    { key: 'actions', label: 'Activity', num: true, hint: 'Logged actions in the window' },
    ...(aiOk ? [
      { key: 'ai_calls', label: 'AI calls', num: true, hint: 'AI requests in the window' },
      { key: 'ai_cost_usd', label: 'AI cost', num: true, money: true, hint: 'Estimated AI spend (USD)' },
    ] : []),
    { key: 'last_seen', label: 'Last active', num: false },
  ];

  const sorted = (() => {
    if (!rows) return [];
    const { key, dir } = sort;
    const mul = dir === 'asc' ? 1 : -1;
    const col = COLS.find((c) => c.key === key) || {};
    return [...rows].sort((a, b) => {
      let va = a[key], vb = b[key];
      if (col.num) { va = Number(va || 0); vb = Number(vb || 0); return (va - vb) * mul; }
      return String(va || '').localeCompare(String(vb || '')) * mul;
    });
  })();

  const clickSort = (k) => setSort((s) => (s.key === k ? { key: k, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key: k, dir: 'desc' }));
  const th = { textAlign: 'left', padding: '8px 10px', fontSize: 11.5, fontWeight: 700, letterSpacing: '.03em',
               textTransform: 'uppercase', color: 'var(--muted)', cursor: 'pointer', whiteSpace: 'nowrap', userSelect: 'none' };
  const td = { padding: '10px', fontSize: 13.5, borderTop: '1px solid var(--rule-soft, var(--rule))', whiteSpace: 'nowrap' };
  const caret = (k) => (sort.key === k ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : '');

  const totals = sorted.reduce((t, r) => ({
    open: t.open + (r.open_cases || 0), total: t.total + (r.total_cases || 0),
    actions: t.actions + (r.actions || 0), ai_calls: t.ai_calls + (r.ai_calls || 0),
    ai_cost: t.ai_cost + (r.ai_cost_usd || 0),
  }), { open: 0, total: 0, actions: 0, ai_calls: 0, ai_cost: 0 });

  return (
    <div style={{ marginTop: 4 }}>
      <div className="lx-between" style={{ alignItems: 'center', marginBottom: 10, flexWrap: 'wrap', gap: 8 }}>
        <div className="lx-muted" style={{ fontSize: 13 }}>
          Per-member usage over the last {days} days. Click a column to sort.
        </div>
        <select className="inp" value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 'auto', height: 36 }}>
          {[7, 30, 90, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </div>

      {err && <div role="alert" style={{ color: 'var(--risk)', fontSize: 13, marginBottom: 10 }}>{err}</div>}
      {!aiOk && !err && (
        <div className="lx-muted" style={{ fontSize: 12.5, marginBottom: 10 }}>
          AI-usage metering isn't enabled on this deployment, so AI columns are hidden.
        </div>
      )}

      {rows === null ? (
        <div className="lx-empty"><p>Loading analytics…</p></div>
      ) : rows.length === 0 ? (
        <div className="lx-empty"><p>No members to report on.</p></div>
      ) : (
        <div style={{ overflowX: 'auto', border: '1px solid var(--rule)', borderRadius: 12 }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 640 }}>
            <thead>
              <tr>
                {COLS.map((c) => (
                  <th key={c.key} title={c.hint || ''} onClick={() => clickSort(c.key)}
                    style={{ ...th, textAlign: c.num ? 'right' : 'left' }}>
                    {c.label}{caret(c.key)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sorted.map((r) => (
                <tr key={r.id} style={{ opacity: r.active ? 1 : 0.55 }}>
                  <td style={td}>
                    <span style={{ fontWeight: 600 }}>{r.name || '—'}</span>
                    {!r.active && <span className="lx-badge lx-badge--muted" style={{ marginLeft: 8 }}>Inactive</span>}
                  </td>
                  <td style={td}>{r.role_label || '—'}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{r.open_cases}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{r.total_cases}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{r.closed_cases}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{r.actions}</td>
                  {aiOk && <td style={{ ...td, textAlign: 'right' }}>{r.ai_calls}</td>}
                  {aiOk && <td style={{ ...td, textAlign: 'right' }}>${(r.ai_cost_usd || 0).toFixed(2)}</td>}
                  <td style={{ ...td, textAlign: 'left', color: 'var(--muted)' }}>{fmtLastSeen(r.last_seen)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr style={{ fontWeight: 700 }}>
                <td style={{ ...td, borderTop: '1px solid var(--rule)' }}>Firm total</td>
                <td style={{ ...td, borderTop: '1px solid var(--rule)' }} />
                <td style={{ ...td, textAlign: 'right', borderTop: '1px solid var(--rule)' }}>{totals.open}</td>
                <td style={{ ...td, textAlign: 'right', borderTop: '1px solid var(--rule)' }}>{totals.total}</td>
                <td style={{ ...td, borderTop: '1px solid var(--rule)' }} />
                <td style={{ ...td, textAlign: 'right', borderTop: '1px solid var(--rule)' }}>{totals.actions}</td>
                {aiOk && <td style={{ ...td, textAlign: 'right', borderTop: '1px solid var(--rule)' }}>{totals.ai_calls}</td>}
                {aiOk && <td style={{ ...td, textAlign: 'right', borderTop: '1px solid var(--rule)' }}>${totals.ai_cost.toFixed(2)}</td>}
                <td style={{ ...td, borderTop: '1px solid var(--rule)' }} />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </div>
  );
}

/** Add a new firm member. Handles both "create new account" and "link existing LexAmplify user". */
function AddMemberModal({ onClose, onSaved, roles }) {
  const [f, setF] = useState({ email: '', name: '', phone: '', role: 'junior', password: '' });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [linkExisting, setLinkExisting] = useState(null); // existing user name
  const [madeCreds, setMadeCreds] = useState(null);       // {email, password, name}
  const [copied, setCopied] = useState(false);
  const set = (k) => (e) => { setF((s) => ({ ...s, [k]: e.target.value })); setErr(''); setLinkExisting(null); };

  const generate = () => {
    const alpha = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    const v = crypto.getRandomValues(new Uint32Array(12));
    setF((s) => ({ ...s, password: [...v].map((x) => alpha[x % alpha.length]).join('') }));
  };

  const submit = async (e, link = false) => {
    if (e) e.preventDefault();
    if (!f.email.trim()) { setErr('Enter their email address.'); return; }
    if (!link && !linkExisting && !f.name.trim()) { setErr('Name is required for a new account.'); return; }
    if (!link && !linkExisting && f.password.length < 8) { setErr('Give a temporary password of at least 8 characters.'); return; }
    setBusy(true); setErr('');
    try {
      const body = {
        email: f.email.trim(),
        name: f.name.trim() || null,
        phone: f.phone.trim() || null,
        role: f.role,
        password: f.password || null,
        link_existing: link,
      };
      const r = await fetch(`${API_BASE}/api/practice/members`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify(body),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (data.code === 'EXISTS') {
          setLinkExisting(data.existing_name || 'this person');
          return;
        }
        throw new Error(data.message || 'Could not add member.');
      }
      if (data.managed) {
        setMadeCreds({ email: f.email.trim(), password: f.password, name: f.name });
      } else {
        onSaved();
      }
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  };

  const copyCreds = async () => {
    try {
      await navigator.clipboard.writeText(`Email: ${madeCreds.email}\nPassword: ${madeCreds.password}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {}
  };

  if (madeCreds) {
    return (
      <Modal title="Account created" onClose={onSaved}
        footer={<button className="lx-btn lx-btn--primary" onClick={onSaved}>Done</button>}>
        <p style={{ marginTop: 0 }}>
          Give {madeCreds.name || 'them'} these sign-in details.
          <b> Nothing has been emailed.</b> They should change the password after their first sign-in.
        </p>
        <div style={{
          background: 'var(--paper-2, var(--bg-card))', padding: 14, borderRadius: 8,
          border: '1px solid var(--rule)', fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: 13,
        }}>
          <div>Email: <b>{madeCreds.email}</b></div>
          <div>Password: <b>{madeCreds.password}</b></div>
        </div>
        <button className="lx-btn lx-btn--ghost lx-btn--sm" style={{ marginTop: 12 }} onClick={copyCreds}>
          {copied ? '✓ Copied' : 'Copy both'}
        </button>
      </Modal>
    );
  }

  // Submit directly — the Password field below is visible so the user
  // can type their own or hit Generate. (Previous version tried to auto-
  // generate on submit via setF, but that's async and submit() read a
  // stale f.password of ''; the backend then rejected with 'at least 8
  // characters' and the modal silently stayed open.)
  const submitClean = (link) => submit(null, link);

  return createPortal(
    <div
      className="modal-overlay active"
      role="dialog"
      aria-modal="true"
      aria-labelledby="modal-member-title"
      onClick={(e) => { if (e.target.classList.contains('modal-overlay') && !busy) onClose(); }}
    >
      <div className="modal-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="modal-member-title" className="modal-title">Add a team member</h2>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close">×</button>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); submitClean(!!linkExisting); }}>
          <div className="modal-body">
            {err && (
              <div style={{
                padding: '8px 12px', background: 'color-mix(in srgb, var(--risk) 8%, transparent)',
                border: '1px solid var(--risk)', borderRadius: '6px',
                color: 'var(--risk)', fontSize: '12px', fontWeight: 500, marginBottom: 10,
              }}>{err}</div>
            )}
            {linkExisting && (
              <div style={{
                padding: '10px 14px', background: 'var(--paper-2)', border: '1px solid var(--rule)',
                borderRadius: 8, fontSize: 13, marginBottom: 10,
              }}>
                <b>{f.email}</b> already has a LexAmplify account. You can add them to your
                practice — they'll keep their own password.
              </div>
            )}

            <div className="form-group">
              <label className="form-label" htmlFor="member-name-input">
                Full name <span style={{ color: 'var(--accent)' }}>*</span>
              </label>
              <input
                id="member-name-input"
                className="form-input"
                autoFocus
                value={f.name}
                onChange={set('name')}
                maxLength={120}
                placeholder="e.g. Priya Verma"
              />
            </div>

            <div className="form-group">
              <label className="form-label" htmlFor="member-email-input">
                Email <span style={{ color: 'var(--accent)' }}>*</span>
              </label>
              <input
                id="member-email-input"
                className="form-input"
                type="email"
                value={f.email}
                onChange={set('email')}
                maxLength={160}
                placeholder="priya.verma@firm.com"
              />
            </div>

            <div className="form-group">
              <label className="form-label" htmlFor="member-role-input">Role</label>
              <select
                id="member-role-input"
                className="form-input"
                value={f.role}
                onChange={set('role')}
                style={{ background: 'var(--bg-card, var(--paper))' }}
              >
                {rolesOrBase(roles).map((r) => (
                  <option key={r.key} value={r.key}>{r.label}</option>
                ))}
              </select>
              <p className="form-hint" style={{ marginTop: 6 }}>{roleHintFor(roles, f.role)}</p>
            </div>

            {!linkExisting && (
              <div className="form-group">
                <label className="form-label" htmlFor="member-password-input">
                  Temporary password <span style={{ color: 'var(--accent)' }}>*</span>
                </label>
                <div style={{ display: 'flex', gap: 8, alignItems: 'stretch' }}>
                  <input
                    id="member-password-input"
                    className="form-input"
                    value={f.password}
                    onChange={set('password')}
                    autoComplete="new-password"
                    maxLength={100}
                    placeholder="At least 8 characters"
                    style={{ flex: 1 }}
                  />
                  <button
                    type="button"
                    className="btn-org btn-org-secondary"
                    onClick={generate}
                    style={{ whiteSpace: 'nowrap' }}
                  >
                    Generate
                  </button>
                </div>
                <p className="form-hint" style={{ marginTop: 6 }}>
                  You'll share this with the member for their first sign-in; they can change it afterwards.
                </p>
              </div>
            )}
          </div>
          <div className="modal-footer">
            <button
              type="button"
              className="btn-org btn-org-secondary"
              onClick={onClose}
              disabled={busy}
            >
              Cancel
            </button>
            {linkExisting ? (
              <button
                type="submit"
                className="btn-org btn-org-primary"
                disabled={busy}
                style={{ background: 'var(--accent)', color: 'var(--on-accent)' }}
              >
                {busy ? 'Adding…' : `Add ${linkExisting} to my practice`}
              </button>
            ) : (
              <button
                type="submit"
                className="btn-org btn-org-primary"
                disabled={busy}
                style={{ background: 'var(--accent)', color: 'var(--on-accent)' }}
              >
                {busy ? 'Adding…' : 'Add member'}
              </button>
            )}
          </div>
        </form>
      </div>
    </div>,
    document.body
  );
}

/** Edit a member — change role or deactivate. */
const GRANT_LEVEL_LABEL = { view: 'Can view', edit: 'Can view & edit' };

/* Per-resource access (granular grants): hand ONE member view/edit on a single
 * case, on top of their role — for a case they wouldn't normally see, or edit
 * rights on one they can only view. Backed by GET/POST/DELETE
 * /api/practice/members/:id/grants (routes/lpms_core.py, perm=manage_team) and
 * utils/resource_grants.py. Senior-only by construction — only a Senior ever
 * opens the Edit modal. Enforced live by can_access() when RESOURCE_GRANTS_ENABLED
 * (default on). */
function MemberGrantsSection({ member }) {
  const [grants, setGrants] = useState(null);   // null = loading
  const [cases, setCases] = useState([]);
  const [rid, setRid] = useState('');
  const [level, setLevel] = useState('view');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const load = useCallback(async () => {
    const [gr, cr] = await Promise.all([
      fetch(`${API_BASE}/api/practice/members/${member.id}/grants`, { credentials: 'include' })
        .then((r) => (r.ok ? r.json() : { grants: [] })).catch(() => ({ grants: [] })),
      fetch(`${API_BASE}/api/practice/cases?per_page=200&sort=updated`, { credentials: 'include' })
        .then((r) => (r.ok ? r.json() : { cases: [] })).catch(() => ({ cases: [] })),
    ]);
    setGrants(Array.isArray(gr.grants) ? gr.grants : []);
    setCases(Array.isArray(cr.cases) ? cr.cases : (cr.items || []));
  }, [member.id]);

  useEffect(() => { load(); }, [load]);

  const grantedCaseIds = new Set((grants || [])
    .filter((g) => g.resource_type === 'lpms_case').map((g) => String(g.resource_id)));
  const pickable = cases.filter((c) => !grantedCaseIds.has(String(c.id)));

  const add = async () => {
    if (!rid) { setErr('Choose a case to share.'); return; }
    setBusy(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/members/${member.id}/grants`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify({ resource_type: 'lpms_case', resource_id: Number(rid), level }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || 'Could not grant access.');
      setRid(''); setLevel('view'); await load();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const remove = async (g) => {
    setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/members/${member.id}/grants`, {
        method: 'DELETE', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify({ resource_type: g.resource_type, resource_id: g.resource_id }),
      });
      if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.message || 'Could not remove access.'); }
      await load();
    } catch (e) { setErr(e.message); }
  };

  return (
    <div style={{ marginTop: 14, paddingTop: 14, borderTop: '1px solid var(--rule)' }}>
      <div style={{ fontWeight: 600, fontSize: 14 }}>Case access</div>
      <div className="lx-muted" style={{ fontSize: 12.5, marginBottom: 10 }}>
        Give {member.name || 'this member'} access to a specific case on top of their role — a case
        they wouldn't normally see, or edit rights on one they can only view.
      </div>
      {err && <div role="alert" style={{ marginBottom: 10, color: 'var(--risk)', fontSize: 12.5 }}>{err}</div>}
      <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap', marginBottom: 12 }}>
        <div style={{ flex: '1 1 180px' }}>
          <label className="lbl">Case</label>
          <select className="inp" value={rid} onChange={(e) => setRid(e.target.value)}
                  disabled={busy || !cases.length} style={{ background: 'var(--bg-card)' }}>
            <option value="">{cases.length ? 'Choose a case…' : 'No cases yet'}</option>
            {pickable.map((c) => (
              <option key={c.id} value={c.id}>{c.case_no ? `${c.case_no} — ` : ''}{c.title || `Case #${c.id}`}</option>
            ))}
          </select>
        </div>
        <div style={{ flex: '0 0 150px' }}>
          <label className="lbl">Access</label>
          <select className="inp" value={level} onChange={(e) => setLevel(e.target.value)}
                  disabled={busy} style={{ background: 'var(--bg-card)' }}>
            <option value="view">Can view</option>
            <option value="edit">Can view & edit</option>
          </select>
        </div>
        <button type="button" className="lx-btn lx-btn--primary lx-btn--sm" onClick={add} disabled={busy || !rid}>
          {busy ? 'Granting…' : 'Grant'}
        </button>
      </div>
      {grants === null ? (
        <div className="lx-muted" style={{ fontSize: 12.5 }}>Loading access…</div>
      ) : grants.length ? (
        <div className="lx-list">
          {grants.map((g) => (
            <div key={`${g.resource_type}:${g.resource_id}`} className="lx-item" style={{ padding: '10px 2px' }}>
              <div className="lx-item__body" style={{ minWidth: 0 }}>
                <div className="lx-item__title" style={{ fontFamily: 'var(--font-sans)', fontWeight: 600, fontSize: 14, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {g.resource_title || `Case #${g.resource_id}`}
                </div>
                <div className="lx-item__meta">{GRANT_LEVEL_LABEL[g.level] || g.level}</div>
              </div>
              <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => remove(g)}>Remove</button>
            </div>
          ))}
        </div>
      ) : (
        <div className="lx-muted" style={{ fontSize: 12.5 }}>
          No extra access granted. {member.name || 'They'} sees only what their role allows.
        </div>
      )}
    </div>
  );
}

function EditMemberModal({ member, onClose, onSaved, roles }) {
  // Pre-select the member's current role: custom roles arrive as role_key
  // (`custom:<id>`); fall back to the base tier.
  const [role, setRole] = useState(member.role_key || member.role);
  const [active, setActive] = useState(member.active !== false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const save = async () => {
    setBusy(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/members/${member.id}`, {
        method: 'PATCH', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify({ role, active: active ? 1 : 0 }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.message || 'Could not save changes.');
      onSaved();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={`Edit ${member.name || member.email}`} onClose={onClose}
      footer={<>
        <button className="lx-btn lx-btn--ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="lx-btn lx-btn--primary" onClick={save} disabled={busy}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      </>}>
      {err && <div role="alert" style={{ marginBottom: 12, color: 'var(--risk)', fontSize: 13 }}>{err}</div>}
      <div><label className="lbl">Role</label>
        <select className="inp" value={role} onChange={(e) => setRole(e.target.value)} style={{ background: 'var(--bg-card)' }}>
          {rolesOrBase(roles).map((r) => (
            <option key={r.key} value={r.key}>{r.label}</option>
          ))}
        </select>
        <div className="lx-muted" style={{ fontSize: 12.5, marginTop: 4 }}>{roleHintFor(roles, role)}</div>
      </div>
      <div className="lx-between" style={{ marginTop: 14, padding: '12px 0', borderTop: '1px solid var(--rule)' }}>
        <div>
          <div style={{ fontWeight: 600, fontSize: 14 }}>Active</div>
          <div className="lx-muted" style={{ fontSize: 12.5 }}>
            Deactivating prevents sign-in but keeps the person's history.
          </div>
        </div>
        <button
          type="button"
          onClick={() => setActive((v) => !v)}
          style={{
            width: 44, height: 26, borderRadius: 999, border: 0,
            background: active ? 'var(--accent)' : 'var(--rule)',
            position: 'relative', cursor: 'pointer', transition: 'background .2s',
          }}
        >
          <span style={{
            position: 'absolute', top: 3, left: active ? 21 : 3,
            width: 20, height: 20, borderRadius: '50%', background: 'var(--paper)',
            transition: 'left .2s', boxShadow: '0 1px 3px rgba(20,28,43,.25)',
          }} />
        </button>
      </div>
      {member.active !== false && <MemberGrantsSection member={member} />}
    </Modal>
  );
}

/* ──────────────────────────────────────────────────────────────────────────────
 * ROLES MANAGER — a firm defines its own role NAMES (e.g. "Associate",
 * "Paralegal", "Managing Partner"). Each custom role maps to one of the three
 * base permission tiers (Junior / Senior / Office staff); only the label the
 * firm sees changes — the underlying access always follows the base tier.
 * CRUD against /api/practice/roles.
 * ────────────────────────────────────────────────────────────────────────────── */

// A small on/off switch for one capability.
function PermToggle({ label, on, onChange, disabled }) {
  return (
    <button type="button" onClick={() => onChange(!on)} disabled={disabled}
      style={{ display: 'flex', alignItems: 'center', gap: 10, width: '100%', textAlign: 'left',
               background: 'transparent', border: 0, padding: '7px 0', cursor: disabled ? 'default' : 'pointer' }}>
      <span style={{ width: 38, height: 22, flexShrink: 0, borderRadius: 999, position: 'relative',
                     background: on ? 'var(--accent)' : 'var(--rule)', transition: 'background .15s' }}>
        <span style={{ position: 'absolute', top: 3, left: on ? 19 : 3, width: 16, height: 16, borderRadius: '50%',
                       background: 'var(--paper)', transition: 'left .15s', boxShadow: '0 1px 2px rgba(20,28,43,.3)' }} />
      </span>
      <span style={{ fontSize: 13.5, color: 'var(--ink)' }}>{label}</span>
    </button>
  );
}

/* The full create/edit form for one role: name, permission level (base tier),
 * case scope, and a toggle per capability. Toggles default to the base tier and
 * the firm flips only what it wants to change. */
function RoleForm({ initial, catalog, basePerms, caseScopes, bases, busy, onCancel, onSave }) {
  const isNew = !initial?.id;
  const [label, setLabel] = useState(initial?.label || '');
  const [base, setBase] = useState(initial?.base_role || 'junior');
  const [scope, setScope] = useState(initial?.case_scope || 'inherit');
  // perms: the effective on/off map. Seed from the role's effective perms, else base defaults.
  const [perms, setPerms] = useState(() => ({ ...(basePerms[initial?.base_role || 'junior'] || {}), ...(initial?.permissions || {}) }));

  // Switching the permission level re-seeds every toggle to that tier's defaults.
  const changeBase = (b) => { setBase(b); setPerms({ ...(basePerms[b] || {}) }); };
  const groups = [...new Set((catalog || []).map((c) => c.group))];

  return (
    <div style={{ border: '1px solid var(--rule)', borderRadius: 12, padding: 16, marginBottom: 14, background: 'var(--paper-2, var(--bg-card))' }}>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 180px' }}>
          <label className="lbl">Role name</label>
          <input className="inp" value={label} maxLength={60} autoFocus placeholder="e.g. Associate, Paralegal"
            onChange={(e) => setLabel(e.target.value)} style={{ background: 'var(--bg-card)' }} />
        </div>
        <div style={{ flex: '0 1 180px' }}>
          <label className="lbl">Permission level</label>
          <select className="inp" value={base} onChange={(e) => changeBase(e.target.value)} style={{ background: 'var(--bg-card)' }}>
            {bases.map((b) => <option key={b.key} value={b.key}>{b.label}</option>)}
          </select>
        </div>
      </div>
      <p className="form-hint" style={{ marginTop: 6 }}>Sets the starting point for every permission below. {ROLE_HINT[base]}</p>

      <div style={{ marginTop: 10 }}>
        <label className="lbl">Which cases this role sees &amp; edits</label>
        <select className="inp" value={scope} onChange={(e) => setScope(e.target.value)} style={{ background: 'var(--bg-card)' }}>
          {(caseScopes || []).map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
        </select>
      </div>

      <div style={{ marginTop: 14 }}>
        <label className="lbl" style={{ marginBottom: 2 }}>Permissions</label>
        <p className="form-hint" style={{ marginTop: 0, marginBottom: 6 }}>Each starts from the permission level above — toggle to override.</p>
        {groups.map((g) => (
          <div key={g} style={{ marginBottom: 8 }}>
            <div style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: '.04em', textTransform: 'uppercase', color: 'var(--muted)', marginTop: 8, marginBottom: 2 }}>{g}</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', columnGap: 18 }}>
              {catalog.filter((c) => c.group === g).map((c) => (
                <PermToggle key={c.key} label={c.label} on={!!perms[c.key]} disabled={busy}
                  onChange={(v) => setPerms((p) => ({ ...p, [c.key]: v }))} />
              ))}
            </div>
          </div>
        ))}
      </div>

      <div style={{ display: 'flex', gap: 8, marginTop: 14, justifyContent: 'flex-end' }}>
        <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={onCancel} disabled={busy}>Cancel</button>
        <button className="lx-btn lx-btn--primary lx-btn--sm" disabled={busy || !label.trim()}
          onClick={() => onSave({ id: initial?.id || null, label: label.trim(), base_role: base,
                                  case_scope: scope, permissions: perms })}>
          {busy ? 'Saving…' : isNew ? 'Create role' : 'Save changes'}
        </button>
      </div>
    </div>
  );
}

function RolesManager({ onClose, onChanged }) {
  const [roles, setRoles] = useState(null);      // custom roles (with effective perms + scope)
  const [bases, setBases] = useState([]);        // base tiers [{key,label}]
  const [catalog, setCatalog] = useState([]);    // [{key,label,group}]
  const [basePerms, setBasePerms] = useState({});// {base: {key:bool}}
  const [caseScopes, setCaseScopes] = useState([]);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(null);  // role being edited, {} = new, null = none
  const dirty = useRef(false);

  const load = useCallback(async () => {
    setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/roles`, { credentials: 'include' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || 'Could not load roles.');
      setRoles(Array.isArray(d.roles) ? d.roles : []);
      setBases(Array.isArray(d.base_roles) ? d.base_roles : []);
      setCatalog(Array.isArray(d.perm_catalog) ? d.perm_catalog : []);
      setBasePerms(d.base_perms || {});
      setCaseScopes(Array.isArray(d.case_scopes) ? d.case_scopes : []);
      if (d.enabled === false) setErr('Custom roles are turned off for this firm.');
    } catch (e) { setErr(e.message); setRoles([]); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const close = () => { if (dirty.current) onChanged?.(); onClose(); };

  const save = async (form) => {
    if (!form.label) { setErr('Give the role a name.'); return; }
    setBusy(true); setErr('');
    const body = { label: form.label, base_role: form.base_role, case_scope: form.case_scope, permissions: form.permissions };
    try {
      const r = await fetch(`${API_BASE}/api/practice/roles${form.id ? `/${form.id}` : ''}`, {
        method: form.id ? 'PATCH' : 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify(body),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || 'Could not save the role.');
      dirty.current = true;
      setEditing(null);
      await load();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const del = async (role) => {
    const warn = role.member_count
      ? `Delete “${role.label}”? ${role.member_count} member${role.member_count === 1 ? '' : 's'} will fall back to the base ${role.base_role_label || role.base_role} role.`
      : `Delete the role “${role.label}”?`;
    if (!window.confirm(warn)) return;
    setBusy(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/practice/roles/${role.id}`, {
        method: 'DELETE', credentials: 'include',
        headers: { 'X-CSRF-TOKEN': csrf() },
      });
      if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.message || 'Could not delete the role.'); }
      dirty.current = true;
      await load();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  // Count how many capabilities a role overrides away from its base tier (for the summary line).
  const overrideCount = (r) => Object.keys(r.overrides || {}).length + (r.case_scope ? 1 : 0);

  return (
    <Modal title="Manage roles" onClose={close}
      footer={<button className="lx-btn lx-btn--primary" onClick={close}>Done</button>}>
      <p className="lx-muted" style={{ marginTop: 0, fontSize: 13, lineHeight: 1.5 }}>
        Name the roles your firm uses, pick a permission level as the starting point, then fine-tune
        exactly what each one can do and which cases it reaches.
      </p>
      {err && <div role="alert" style={{ marginBottom: 12, color: 'var(--risk)', fontSize: 13 }}>{err}</div>}

      {/* New-role form */}
      {editing && !editing.id && (
        <RoleForm initial={{}} catalog={catalog} basePerms={basePerms} caseScopes={caseScopes}
          bases={bases} busy={busy} onCancel={() => setEditing(null)} onSave={save} />
      )}

      {/* Existing custom roles */}
      {roles === null ? (
        <div className="lx-muted" style={{ fontSize: 13 }}>Loading…</div>
      ) : roles.length === 0 && !editing ? (
        <div className="lx-muted" style={{ fontSize: 13, marginBottom: 12 }}>No custom roles yet — your team uses the three base levels.</div>
      ) : (
        <div className="lx-list" style={{ marginBottom: 14 }}>
          {roles.map((r) => (
            editing && editing.id === r.id ? (
              <RoleForm key={r.id} initial={r} catalog={catalog} basePerms={basePerms} caseScopes={caseScopes}
                bases={bases} busy={busy} onCancel={() => setEditing(null)} onSave={save} />
            ) : (
              <div key={r.id} className="lx-item" style={{ padding: '12px 2px', alignItems: 'center' }}>
                <div className="lx-item__body" style={{ minWidth: 0 }}>
                  <div className="lx-item__title" style={{ fontFamily: 'var(--font-sans)', fontWeight: 600, fontSize: 14 }}>{r.label}</div>
                  <div className="lx-item__meta">
                    {r.base_role_label || r.base_role} level
                    {overrideCount(r) ? ` · ${overrideCount(r)} customised` : ''}
                    {r.member_count ? ` · ${r.member_count} member${r.member_count === 1 ? '' : 's'}` : ''}
                  </div>
                </div>
                <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => setEditing(r)} disabled={busy}>
                  <Ic.Edit size={13} /> Edit
                </button>
                <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => del(r)} disabled={busy}>
                  <Ic.Trash size={13} />
                </button>
              </div>
            )
          ))}
        </div>
      )}

      {/* Add-role trigger */}
      {!editing && (
        <div style={{ borderTop: '1px solid var(--rule)', paddingTop: 14 }}>
          <button className="lx-btn lx-btn--primary lx-btn--sm" onClick={() => setEditing({})} disabled={busy || roles === null}>
            <Ic.Plus size={13} /> New role
          </button>
        </div>
      )}
    </Modal>
  );
}

/* ──────────────────────────────────────────────────────────────────────────────
 * GROUPS SECTION — teams within the practice. A case tagged with a group is
 * shared with everyone in that group (collaborative access, per the Model B
 * SQL filter in utils/lpms_store.py:case_visible_sql).
 * ────────────────────────────────────────────────────────────────────────────── */

function GroupsSection({ firmMembers, canManage }) {
  const [teams, setTeams] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [manage, setManage] = useState(null);     // {id, name} being managed

  const load = useCallback(async () => {
    setLoading(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/teams`, { credentials: 'include' });
      if (!r.ok) throw new Error('Could not load groups.');
      const d = await r.json();
      setTeams(Array.isArray(d.teams) ? d.teams : []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  return (
    <div data-tour="groups-section" style={{ marginTop: 30, paddingTop: 20, borderTop: '1px solid var(--rule)' }}>
      <div className="lx-between" style={{ padding: '0 0 14px', alignItems: 'center' }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 15, fontFamily: 'var(--font-serif)' }}>Groups within your practice</h3>
          <p className="lx-muted" style={{ margin: '4px 0 0', fontSize: 12.5 }}>
            Add people to a group so every member sees cases tagged with that group.
          </p>
        </div>
      </div>

      {err && <div role="alert" style={{ color: 'var(--risk)', fontSize: 13, marginBottom: 10 }}>{err}</div>}

      <div className="lx-list">
        {loading ? (
          <div className="lx-empty" style={{ padding: '14px 0' }}><p>Loading groups…</p></div>
        ) : teams.length === 0 ? (
          <div className="lx-empty" style={{ padding: '14px 0' }}>
            <p>No groups yet. Create one from the Matters page ("New team" button).</p>
          </div>
        ) : teams.map((t) => (
          <div className="lx-item" key={t.id} style={{ padding: '12px 2px' }}>
            <div className="lx-item__ico"><Ic.Users size={16} /></div>
            <div className="lx-item__body">
              <div className="lx-item__title" style={{ fontFamily: 'var(--font-sans)', fontWeight: 600, fontSize: 14.5 }}>{t.name}</div>
              {t.description && <div className="lx-item__meta">{t.description}</div>}
            </div>
            <button
              type="button"
              className="lx-btn lx-btn--ghost lx-btn--sm"
              data-tour="manage-group-btn"
              onClick={() => setManage(t)}
            >
              Manage members
            </button>
          </div>
        ))}
      </div>

      {manage && (
        <ManageGroupModal
          team={manage}
          firmMembers={firmMembers}
          canManage={canManage}
          onClose={() => setManage(null)}
        />
      )}
    </div>
  );
}

/** Manage a group's roster — add from firm members, remove existing. */
function ManageGroupModal({ team, firmMembers, canManage, onClose }) {
  const [roster, setRoster] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [toAdd, setToAdd] = useState('');       // selected user_id to add

  const load = useCallback(async () => {
    setLoading(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/teams/${team.id}/roster`, { credentials: 'include' });
      if (!r.ok) throw new Error('Could not load this group.');
      const d = await r.json();
      setRoster(Array.isArray(d.roster) ? d.roster : []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }, [team.id]);

  useEffect(() => { load(); }, [load]);

  // Firm members not already in the group — eligible to be added.
  const inGroupIds = new Set(roster.map((r) => r.user_id));
  const eligible = (firmMembers || []).filter(
    (fm) => fm.user_id && fm.active !== false && !inGroupIds.has(fm.user_id),
  );

  const add = async () => {
    const uid = Number(toAdd);
    if (!uid) { setErr('Pick someone to add first.'); return; }
    setBusy(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/teams/${team.id}/members`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf() },
        body: JSON.stringify({ user_id: uid }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || 'Could not add that person.');
      setToAdd('');
      await load();
      window.dispatchEvent(new Event('lx:group-member-added'));
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (userId) => {
    setBusy(true); setErr('');
    try {
      const r = await fetch(`${API_BASE}/api/teams/${team.id}/members/${userId}`, {
        method: 'DELETE', credentials: 'include',
        headers: { 'X-CSRF-TOKEN': csrf() },
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.message || 'Could not remove that person.');
      await load();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={`Members of “${team.name}”`} onClose={onClose}
      footer={<button className="lx-btn lx-btn--ghost" onClick={onClose} disabled={busy}>Close</button>}>
      {err && <div role="alert" style={{ marginBottom: 12, color: 'var(--risk)', fontSize: 13 }}>{err}</div>}

      {/* Add row — Senior / team owner only. */}
      {canManage && (
        <div style={{ padding: '0 0 14px', borderBottom: '1px solid var(--rule)', marginBottom: 14 }}>
          <label className="lbl">Add from your firm</label>
          {eligible.length === 0 ? (
            <div className="lx-muted" style={{ fontSize: 13 }}>
              Everyone in your firm is already in this group.
            </div>
          ) : (
            <div className="lx-row" style={{ gap: 10, flexWrap: 'wrap' }}>
              <select
                className="inp"
                value={toAdd}
                onChange={(e) => setToAdd(e.target.value)}
                style={{ flex: 1, minWidth: 220, background: 'var(--bg-card)' }}
              >
                <option value="">Pick a firm member…</option>
                {eligible.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.name || m.email} — {ROLE_LABEL[m.role] || m.role}
                  </option>
                ))}
              </select>
              <button className="lx-btn lx-btn--primary lx-btn--sm" onClick={add} disabled={busy || !toAdd}>
                {busy ? 'Adding…' : 'Add to group'}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Current roster */}
      <div className="lbl">In this group ({roster.length})</div>
      <div className="lx-list">
        {loading ? (
          <div className="lx-empty" style={{ padding: '12px 0' }}><p>Loading…</p></div>
        ) : roster.length === 0 ? (
          <div className="lx-empty" style={{ padding: '12px 0' }}><p>Just the owner so far.</p></div>
        ) : roster.map((r) => {
          const initial = (r.name || r.email || 'A').trim().charAt(0).toUpperCase();
          const isOwner = r.role === 'owner';
          return (
            <div className="lx-item" key={r.user_id} style={{ padding: '10px 2px' }}>
              <div className="rail__avatar" style={{ width: 32, height: 32, flexShrink: 0, fontSize: 13 }}>{initial}</div>
              <div className="lx-item__body">
                <div className="lx-item__title" style={{ fontFamily: 'var(--font-sans)', fontWeight: 600, fontSize: 14 }}>
                  {r.name || r.email || 'Member'}
                </div>
                <div className="lx-item__meta">{r.email}</div>
              </div>
              <span className={`lx-badge ${isOwner ? 'lx-badge--ok' : 'lx-badge--muted'}`} style={{ minWidth: 70, justifyContent: 'center' }}>
                {isOwner ? 'Owner' : 'Member'}
              </span>
              {canManage && !isOwner && (
                <button
                  type="button"
                  className="lx-btn lx-btn--ghost lx-btn--sm"
                  style={{ padding: '4px 10px', fontSize: 11 }}
                  onClick={() => remove(r.user_id)}
                  disabled={busy}
                >
                  Remove
                </button>
              )}
            </div>
          );
        })}
      </div>
    </Modal>
  );
}

/** AI usage (3 levels) + credit balance. Senior-gated: the endpoints return 403
    for non-seniors, which we surface as a friendly "ask your Senior Advocate"
    message. Metadata only — token counts and estimated cost, never content. */
const USD = (n) => `$${Number(n || 0).toFixed(2)}`;
const NUM = (n) => Number(n || 0).toLocaleString();

function UsageSection() {
  const [level, setLevel] = useState('org');     // 'org' | 'teams' | 'members'
  const [days, setDays] = useState(30);
  const [org, setOrg] = useState(null);
  const [teams, setTeams] = useState(null);
  const [members, setMembers] = useState(null);
  const [credits, setCredits] = useState(null);
  const [loading, setLoading] = useState(true);
  const [state, setState] = useState('ok');      // 'ok' | 'forbidden' | 'nofirm' | 'error'

  const load = useCallback(async () => {
    setLoading(true); setState('ok');
    try {
      const q = `?days=${days}`;
      const get = (p) => fetch(`${API_BASE}/api/practice/${p}${p === 'usage/credits' ? '' : q}`, { credentials: 'include' });
      const [ro, rt, rm, rc] = await Promise.all([
        get('usage/org'), get('usage/teams'), get('usage/members'), get('usage/credits'),
      ]);
      if (ro.status === 403) {
        const d = await ro.json().catch(() => ({}));
        setState(d.code === 'NO_FIRM' ? 'nofirm' : 'forbidden');
        return;
      }
      if (!ro.ok) throw new Error('load failed');
      setOrg(await ro.json());
      setTeams(rt.ok ? await rt.json() : null);
      setMembers(rm.ok ? await rm.json() : null);
      setCredits(rc.ok ? await rc.json() : null);
    } catch {
      setState('error');
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => { load(); }, [load]);

  if (state === 'nofirm') {
    return (
      <div className="lx-empty" style={{ padding: '28px 0' }}>
        <div className="lx-empty__ico"><Ic.Sparkle size={22} /></div>
        <h4>Set up your practice first</h4>
        <p>Create your practice from the Matters page to see AI usage.</p>
      </div>
    );
  }
  if (state === 'forbidden') {
    return (
      <div className="lx-empty" style={{ padding: '28px 0' }}>
        <div className="lx-empty__ico"><Ic.Shield size={22} /></div>
        <h4>Senior Advocates only</h4>
        <p>AI usage and credits are visible to your firm&rsquo;s Senior Advocate. Ask them to share a summary.</p>
      </div>
    );
  }

  const totals = org?.totals || {};

  return (
    <>
      {/* Credit balance */}
      <div className="lx-card lx-card--pad" style={{ marginBottom: 18, background: 'var(--surface-2, transparent)' }}>
        <div className="lx-between" style={{ alignItems: 'center', marginBottom: 10 }}>
          <div style={{ fontWeight: 600, fontSize: 14.5 }}>AI credits</div>
          {credits && (
            <span className={`lx-badge ${credits.free_trial ? 'lx-badge--muted' : 'lx-badge--ok'}`}>
              {credits.free_trial ? 'Free trial' : 'Active plan'}
            </span>
          )}
        </div>
        {credits ? (
          <>
            <div className="lx-row" style={{ gap: 28, flexWrap: 'wrap' }}>
              <Stat label="Balance" value={NUM(credits.balance)} />
              <Stat label="Allocation" value={NUM(credits.allocation)} />
              <Stat label="Consumed" value={NUM(credits.consumed)} />
            </div>
            {credits.allocation > 0 && (
              <div style={{ marginTop: 14, height: 8, borderRadius: 4, background: 'var(--rule)', overflow: 'hidden' }}>
                <div style={{
                  height: '100%',
                  width: `${Math.min(100, Math.max(0, 100 * credits.consumed / credits.allocation))}%`,
                  background: credits.balance <= 0 ? 'var(--risk)' : 'var(--accent, #6b4df0)',
                }} />
              </div>
            )}
            <div className="lx-muted" style={{ marginTop: 10, fontSize: 12.5, lineHeight: 1.5 }}>
              {credits.enforcing
                ? 'Enforcement is on: AI requests are blocked once the balance reaches zero.'
                : 'Observe mode: usage is tracked but AI requests are never blocked yet.'}
              {credits.enabled === false && ' Credit tracking is currently disabled.'}
            </div>
          </>
        ) : (
          <div className="lx-muted">Credit information is unavailable.</div>
        )}
      </div>

      {/* Window + level controls */}
      <div className="lx-between" style={{ alignItems: 'center', marginBottom: 14, flexWrap: 'wrap', gap: 10 }}>
        <div className="lx-row" style={{ gap: 6 }}>
          {[['org', 'Firm'], ['teams', 'Teams'], ['members', 'Members']].map(([id, label]) => (
            <button key={id} className={`lx-btn lx-btn--sm ${level === id ? 'lx-btn--primary' : 'lx-btn--ghost'}`} onClick={() => setLevel(id)}>
              {label}
            </button>
          ))}
        </div>
        <div className="lx-row" style={{ gap: 6 }}>
          {[7, 30, 90].map((d) => (
            <button key={d} className={`lx-btn lx-btn--sm ${days === d ? 'lx-btn--primary' : 'lx-btn--ghost'}`} onClick={() => setDays(d)}>
              {d}d
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="lx-empty"><p>Loading usage…</p></div>
      ) : state === 'error' ? (
        <div role="alert" style={{ color: 'var(--risk)', fontSize: 13 }}>Could not load AI usage.</div>
      ) : (
        <>
          {/* Firm totals headline (always shown) */}
          <div className="lx-row" style={{ gap: 28, flexWrap: 'wrap', marginBottom: 18 }}>
            <Stat label="Calls" value={NUM(totals.calls)} />
            <Stat label="Tokens" value={NUM(totals.total_tokens)} />
            <Stat label="Est. cost" value={USD(totals.est_cost_usd)} />
            <Stat label="Avg latency" value={`${NUM(totals.avg_latency_ms)} ms`} />
          </div>

          {level === 'org' && (
            <>
              <UsageTable
                title="By model"
                cols={['Model', 'Calls', 'Tokens', 'Est. cost']}
                rows={(org?.by_model || []).map((m) => [m.model || '—', NUM(m.calls), NUM(m.total_tokens), USD(m.est_cost_usd)])}
              />
              <UsageTable
                title="By day"
                cols={['Day', 'Calls', 'Tokens', 'Est. cost']}
                rows={(org?.by_day || []).map((m) => [m.day, NUM(m.calls), NUM(m.total_tokens), USD(m.est_cost_usd)])}
              />
            </>
          )}

          {level === 'teams' && (
            <UsageTable
              title="By team"
              note={teams?.overlaps ? 'A member on several teams is counted under each, so team totals can exceed the firm total.' : null}
              cols={['Team', 'Members', 'Calls', 'Tokens', 'Est. cost']}
              rows={(teams?.teams || []).map((t) => [t.team_name, NUM(t.members), NUM(t.calls), NUM(t.total_tokens), USD(t.est_cost_usd)])}
            />
          )}

          {level === 'members' && (
            <UsageTable
              title="By member"
              cols={['Member', 'Role', 'Calls', 'Tokens', 'Est. cost']}
              rows={(members?.members || []).map((m) => [m.name || '—', ROLE_LABEL[m.role] || m.role || '—', NUM(m.calls), NUM(m.total_tokens), USD(m.est_cost_usd)])}
            />
          )}
        </>
      )}

      <p className="lx-muted" style={{ marginTop: 16, fontSize: 12.5, lineHeight: 1.5 }}>
        Metadata only — call counts, token totals and estimated cost. No prompt or
        document content is ever recorded.
      </p>
    </>
  );
}

function Stat({ label, value }) {
  return (
    <div>
      <div style={{ fontSize: 22, fontWeight: 700, fontFamily: 'var(--font-sans)' }}>{value}</div>
      <div className="lx-muted" style={{ fontSize: 12 }}>{label}</div>
    </div>
  );
}

function UsageTable({ title, cols, rows, note }) {
  return (
    <div style={{ marginBottom: 20 }}>
      <div style={{ fontWeight: 600, fontSize: 13.5, marginBottom: 8 }}>{title}</div>
      {note && <div className="lx-muted" style={{ fontSize: 12, marginBottom: 8, lineHeight: 1.5 }}>{note}</div>}
      {rows.length === 0 ? (
        <div className="lx-muted" style={{ fontSize: 13 }}>No activity in this period.</div>
      ) : (
        <div className="lx-table-wrap" style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr>
                {cols.map((c, i) => (
                  <th key={c} style={{ textAlign: i === 0 ? 'left' : 'right', padding: '7px 10px', borderBottom: '1px solid var(--rule)', color: 'var(--muted)', fontWeight: 600 }}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((cell, ci) => (
                    <td key={ci} style={{ textAlign: ci === 0 ? 'left' : 'right', padding: '7px 10px', borderBottom: '1px solid var(--rule)', fontVariantNumeric: 'tabular-nums' }}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
