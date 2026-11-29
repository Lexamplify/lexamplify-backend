import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import useOnboardingStore from '../../stores/useOnboardingStore.js';
import '../../styles/onboarding-wizard.css';

const API = import.meta.env.VITE_API_BASE_URL || '';

const PRACTICE_TYPES = [
  { key: 'solo', t: 'Solo practice', s: 'Just me' },
  { key: 'small', t: 'Chamber, 2–10', s: 'Small firm or chambers' },
  { key: 'mid', t: 'Firm, 11–50', s: 'Mid-size firm' },
  { key: 'large', t: 'Firm, 50+', s: 'Large / full-service' },
  { key: 'inhouse', t: 'In-house', s: 'Company legal team' },
  { key: 'other', t: 'Other', s: 'Govt, academic, etc.' },
];
const ROLES = [
  { v: 'senior', label: 'Senior Advocate', help: 'Full access — sees every case, manages the team and settings.' },
  { v: 'junior', label: 'Junior Advocate', help: 'Sees cases assigned to them and their teams; can draft and research.' },
  { v: 'staff', label: 'Office Staff', help: 'Handles appointments and client contacts; limited case access.' },
];
const TOTAL = 2;

export default function OnboardingWizard() {
  const showWizard = useOnboardingStore((s) => s.showWizard);
  const storeFirm = useOnboardingStore((s) => s.firmName);
  const updateFirmName = useOnboardingStore((s) => s.updateFirmName);
  const updateOnboarding = useOnboardingStore((s) => s.updateOnboarding);
  const completeWizard = useOnboardingStore((s) => s.completeWizard);
  const navigate = useNavigate();

  const [step, setStep] = useState(0);        // 0 = practice, 1 = invite, 2 = done
  const [firm, setFirm] = useState(storeFirm || '');
  const [ptype, setPtype] = useState('solo');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('junior');
  const [invites, setInvites] = useState([]);
  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState('');
  const [err, setErr] = useState('');
  const [inviteReport, setInviteReport] = useState(null); // {sent, failed:[{email,reason}]}

  if (!showWizard) return null;

  const addInvite = () => {
    const e = email.trim().toLowerCase();
    if (!e || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e)) { setErr('Enter a valid email address.'); return; }
    if (invites.some((i) => i.email === e)) { setErr('That email is already in the list.'); return; }
    setInvites([...invites, { email: e, role }]);
    setEmail(''); setErr('');
  };

  // Sends each invite and REPORTS the outcome — a failed invite is no longer
  // swallowed; the user sees exactly which ones didn't go through and why.
  const sendInvites = async () => {
    const failed = [];
    for (const inv of invites) {
      try {
        const res = await fetch(`${API}/api/practice/members/invite`, {
          method: 'POST', credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: inv.email, role: inv.role }),
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          failed.push({ email: inv.email, reason: data.message || data.error || `Failed (${res.status})` });
        }
      } catch {
        failed.push({ email: inv.email, reason: 'Could not reach the server' });
      }
    }
    return { sent: invites.length - failed.length, failed };
  };

  const finishStep1 = async () => {
    const name = firm.trim();
    if (!name) { setErr('Give your practice a name so your matters and team have a home.'); return; }
    setBusy(true); setBusyLabel('Saving…'); setErr('');
    const ok = await updateFirmName(name);
    // Persist the practice type too (stored in onboarding) so the choice isn't lost.
    updateOnboarding({ practice_type: ptype });
    setBusy(false); setBusyLabel('');
    if (!ok) { setErr('Could not save your practice name. Check your connection and try again.'); return; }
    setStep(1);
  };

  const finish = async () => {
    setBusy(true); setErr('');
    let report = { sent: 0, failed: [] };
    if (invites.length) { setBusyLabel(`Sending ${invites.length} invite${invites.length > 1 ? 's' : ''}…`); report = await sendInvites(); }
    setBusyLabel('Finishing…');
    const ok = await completeWizard();
    setBusy(false); setBusyLabel('');
    if (!ok) { setErr('We couldn’t finish setting up just now — please try again.'); return; }
    setInviteReport(report);
    setStep(2); // success confirmation
  };

  // Escape hatch — mark setup complete and leave, so a user is never trapped.
  const skipSetup = async () => {
    setBusy(true); setBusyLabel('Skipping…');
    const ok = await completeWizard();
    setBusy(false); setBusyLabel('');
    if (ok) navigate('/start'); else setErr('Could not skip right now — please try again.');
  };

  const go = () => navigate('/start');

  return (
    <div className="obw-overlay">
      <div className="obw-top">
        <div className="obw-brand"><span className="obw-brand-mark">L</span> LexAmplify</div>
        {step < 2 && (
          <div className="obw-progress">
            {Array.from({ length: TOTAL }).map((_, i) => (
              <span key={i} className={`obw-seg ${i <= step ? 'on' : ''}`} />
            ))}
          </div>
        )}
        {step < 2
          ? <button type="button" className="obw-link" onClick={skipSetup} disabled={busy} title="Finish setup later">Skip setup</button>
          : <span className="obw-step-label">All set</span>}
      </div>

      <div className="obw-body">
        {step === 0 && (
          <form className="obw-card" onSubmit={(e) => { e.preventDefault(); finishStep1(); }}>
            <div className="obw-eyebrow">Your practice · Step 1 of {TOTAL}</div>
            <h1 className="obw-h1">Set up your chamber.</h1>
            <p className="obw-sub">This is the practice your matters, clients and teammates live under. You can change it later in Settings.</p>

            <div className="obw-field">
              <label className="obw-label">Practice / chamber name</label>
              <input className="obw-input" value={firm} onChange={(e) => setFirm(e.target.value)}
                     placeholder="e.g. Sharma & Associates" autoFocus maxLength={120} />
            </div>

            <div className="obw-field">
              <label className="obw-label">What best describes it?</label>
              <div className="obw-grid">
                {PRACTICE_TYPES.map((p) => (
                  <button type="button" key={p.key}
                          className={`obw-tile ${ptype === p.key ? 'sel' : ''}`}
                          onClick={() => setPtype(p.key)}>
                    <div className="obw-tile-t">{p.t}</div>
                    <div className="obw-tile-s">{p.s}</div>
                  </button>
                ))}
              </div>
            </div>

            {err && <div className="obw-err">{err}</div>}
            <div className="obw-actions">
              <button type="submit" className="obw-btn" disabled={busy}>{busy ? (busyLabel || 'Saving…') : 'Continue →'}</button>
            </div>
          </form>
        )}

        {step === 1 && (
          <div className="obw-card">
            <button className="obw-back" onClick={() => setStep(0)}>← Back</button>
            <div className="obw-eyebrow">Optional · Step 2 of {TOTAL}</div>
            <h1 className="obw-h1">Invite your team.</h1>
            <p className="obw-sub">They’ll join <strong>{firm || 'your practice'}</strong> the moment they sign in with their email — with the role you pick. You can invite more anytime from the Team page.</p>

            <div className="obw-invite-row">
              <div className="obw-field" style={{ margin: 0 }}>
                <label className="obw-label">Email address</label>
                <input className="obw-input" value={email} onChange={(e) => setEmail(e.target.value)}
                       placeholder="name@firm.com" onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), addInvite())} />
              </div>
              <div className="obw-field" style={{ margin: 0 }}>
                <label className="obw-label">Role</label>
                <select className="obw-select" value={role} onChange={(e) => setRole(e.target.value)}>
                  {ROLES.map((r) => <option key={r.v} value={r.v}>{r.label}</option>)}
                </select>
              </div>
              <button className="obw-btn obw-btn--ghost" style={{ height: 48 }} onClick={addInvite}>Add</button>
            </div>
            <p className="obw-role-help">{ROLES.find((r) => r.v === role)?.help}</p>

            {invites.map((inv) => (
              <div className="obw-chip" key={inv.email}>
                <span>{inv.email}</span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span className="obw-chip-role">{ROLES.find((r) => r.v === inv.role)?.label}</span>
                  <button className="obw-chip-x" onClick={() => setInvites(invites.filter((i) => i.email !== inv.email))}>×</button>
                </span>
              </div>
            ))}

            {err && <div className="obw-err">{err}</div>}
            <div className="obw-actions">
              <button className="obw-btn" onClick={finish} disabled={busy}>
                {busy ? (busyLabel || 'Working…')
                  : invites.length ? `Send ${invites.length} invite${invites.length > 1 ? 's' : ''} & finish →` : 'Finish →'}
              </button>
              {!invites.length && <button className="obw-link" onClick={finish} disabled={busy}>Skip for now</button>}
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="obw-card obw-card--center">
            <div className="obw-done-mark">✓</div>
            <h1 className="obw-h1">You’re all set.</h1>
            <p className="obw-sub"><strong>{firm || 'Your practice'}</strong> is ready. Next, create your first matter or add a client from the hub.</p>

            {inviteReport && inviteReport.sent > 0 && (
              <div className="obw-note obw-note--ok">
                {inviteReport.sent} invite{inviteReport.sent > 1 ? 's' : ''} sent. They’ll join when they sign in with their email.
              </div>
            )}
            {inviteReport && inviteReport.failed.length > 0 && (
              <div className="obw-note obw-note--warn">
                {inviteReport.failed.length} invite{inviteReport.failed.length > 1 ? 's' : ''} didn’t go through:
                <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
                  {inviteReport.failed.map((f) => <li key={f.email}>{f.email} — {f.reason}</li>)}
                </ul>
                <div style={{ marginTop: 6, fontSize: 12.5 }}>You can re-invite them anytime from the Team page.</div>
              </div>
            )}

            <div className="obw-actions">
              <button className="obw-btn" onClick={go}>Go to my workspace →</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
