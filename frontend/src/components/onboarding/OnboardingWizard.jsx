import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import useOnboardingStore from '../../stores/useOnboardingStore.js';
import { useSettings } from '../../store/useSettings.js';
import BrandMark from '../BrandMark.jsx';
import '../../styles/onboarding-wizard.css';

const API = import.meta.env.VITE_API_BASE_URL || '';

// Everything lexlegis spreads across 9 steps, collected on ONE screen.
const PERSONAS = [
  { v: 'litigator', t: 'Litigator / Advocate', s: 'Courts, tribunals, pleadings' },
  { v: 'corporate', t: 'Corporate lawyer', s: 'Transactions, contracts, advisory' },
  { v: 'inhouse', t: 'In-house counsel', s: 'Legal team inside a company' },
  { v: 'compliance', t: 'Compliance / CS / CA', s: 'Filings, registers, regulatory' },
  { v: 'paralegal', t: 'Paralegal / Legal ops', s: 'Research, documents, matter admin' },
  { v: 'student', t: 'Law student / Researcher', s: 'Study, moots, academic work' },
  { v: 'judge', t: 'Judge / Judicial officer', s: 'Bench, tribunal, registry' },
  { v: 'other', t: 'Other', s: 'Tell us in a few words' },
];
const FIRM_SIZES = [
  { v: 'solo', t: 'Solo practice', s: 'Just me' },
  { v: 'small', t: 'Law firm, 2–10', s: 'Small firm or chambers' },
  { v: 'mid', t: 'Law firm, 11–50', s: 'Mid-size firm' },
  { v: 'large', t: 'Law firm, 50+', s: 'Large / full-service firm' },
  { v: 'company', t: 'Company, in-house', s: 'Legal or compliance team' },
  { v: 'govt', t: 'Government / PSU / Regulator', s: 'Public sector' },
  { v: 'academic', t: 'University / Academic', s: 'Faculty, institute, research centre' },
  { v: 'other', t: 'Other', s: 'Tell us in a few words' },
];
const AREAS = [
  'Civil litigation', 'Criminal', 'Arbitration', 'Corporate / M&A', 'Banking & Finance',
  'Insolvency (IBC)', 'Direct tax', 'GST & Indirect tax', 'Intellectual property', 'Real estate',
  'Labour & Employment', 'Family', 'Competition', 'Securities (SEBI)', 'Data privacy',
  'Environment', 'Constitutional', 'Consumer',
];
const MAX_AREAS = 5;
const USES = [
  { v: 'research', t: 'Legal research', s: 'Judgments, statutes, answers with citations' },
  { v: 'drafting', t: 'Drafting', s: 'Pleadings, notices, opinions, templates' },
  { v: 'review', t: 'Reviewing documents', s: 'Read, compare and pull facts out of files' },
  { v: 'contracts', t: 'Contracts', s: 'Redlines, approvals, e-sign, renewals' },
  { v: 'hearings', t: 'Court cases & hearings', s: 'Cause lists, orders, next dates' },
  { v: 'compliance', t: 'Compliance', s: 'Obligation registers and due dates' },
];
const FONTS = [
  { v: 'serif', t: 'LexAmplify Brief', s: 'Our reading face — the default' },
  { v: 'editorial', t: 'Editorial', s: 'Spectral · elegant, book-like' },
  { v: 'sans', t: 'Clean Sans', s: 'Space Grotesk · crisp, modern' },
];
const SIZES = [{ v: 'sm', t: 'A−' }, { v: 'md', t: 'Default' }, { v: 'lg', t: 'A+' }];
const PLANS = [
  { v: 'free', t: 'Free', s: 'Try it — no card needed', note: 'Free' },
  { v: 'solo', t: 'Solo', s: 'Advocates practising on their own', note: 'Upgrade from Billing' },
  { v: 'starter', t: 'Starter', s: 'Small firms & chambers of 2–10', note: 'Upgrade from Billing' },
  { v: 'pro', t: 'Pro', s: 'Growing firms & in-house teams', note: 'Upgrade from Billing' },
];
const ROLES = [
  { v: 'senior', label: 'Senior Advocate', help: 'Full access — sees every case, manages the team and settings.' },
  { v: 'junior', label: 'Junior Advocate', help: 'Sees cases assigned to them and their teams; can draft and research.' },
  { v: 'staff', label: 'Office Staff', help: 'Handles appointments and client contacts; limited case access.' },
];

export default function OnboardingWizard() {
  const showWizard = useOnboardingStore((s) => s.showWizard);
  const storeFirm = useOnboardingStore((s) => s.firmName);
  const ob = useOnboardingStore((s) => s.onboarding);
  const updateFirmName = useOnboardingStore((s) => s.updateFirmName);
  const updateOnboarding = useOnboardingStore((s) => s.updateOnboarding);
  const completeWizard = useOnboardingStore((s) => s.completeWizard);
  const applyUi = useSettings((s) => s.update);
  const navigate = useNavigate();

  // About you
  const [firstName, setFirstName] = useState(ob?.first_name || '');
  const [lastName, setLastName] = useState(ob?.last_name || '');
  const [country, setCountry] = useState(ob?.country || 'India');
  const [firm, setFirm] = useState(storeFirm || '');
  const [phone, setPhone] = useState(ob?.phone || '');
  // Work
  const [persona, setPersona] = useState(ob?.persona || '');
  const [ptype, setPtype] = useState(ob?.practice_type || 'solo');
  const [areas, setAreas] = useState(Array.isArray(ob?.practice_areas) ? ob.practice_areas : []);
  const [uses, setUses] = useState(Array.isArray(ob?.use_cases) ? ob.use_cases : []);
  // Reading
  const [fontType, setFontType] = useState(ob?.reading_type || 'serif');
  const [fontText, setFontText] = useState(ob?.reading_text || 'md');
  // Matter + plan
  const [matter, setMatter] = useState(ob?.first_matter || '');
  const [plan, setPlan] = useState(ob?.plan_interest || 'free');
  // Invites
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('junior');
  const [invites, setInvites] = useState([]);

  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState('');
  const [err, setErr] = useState('');
  const [done, setDone] = useState(false);
  const [inviteReport, setInviteReport] = useState(null);

  // Stay mounted through the success screen: completeWizard() flips showWizard
  // off, so without `|| done` the "all set" confirmation would never render.
  if (!showWizard && !done) return null;

  const toggleArea = (a) => {
    setErr('');
    setAreas((cur) => cur.includes(a) ? cur.filter((x) => x !== a)
      : cur.length >= MAX_AREAS ? (setErr(`You can pick up to ${MAX_AREAS} areas.`), cur) : [...cur, a]);
  };
  const toggleUse = (v) => setUses((cur) => cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]);

  // Reading font applies to the whole app live, the moment it's chosen.
  const pickFont = (v) => { setFontType(v); applyUi({ type: v }); };
  const pickSize = (v) => { setFontText(v); applyUi({ text: v }); };

  const addInvite = () => {
    const e = email.trim().toLowerCase();
    if (!e || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e)) { setErr('Enter a valid email address.'); return; }
    if (invites.some((i) => i.email === e)) { setErr('That email is already in the list.'); return; }
    setInvites([...invites, { email: e, role }]); setEmail(''); setErr('');
  };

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
      } catch { failed.push({ email: inv.email, reason: 'Could not reach the server' }); }
    }
    return { sent: invites.length - failed.length, failed };
  };

  const finish = async () => {
    const name = firm.trim();
    if (!name) { setErr('Give your practice a name so your matters and team have a home.'); return; }
    setBusy(true); setErr('');
    setBusyLabel('Saving your practice…');
    const okName = await updateFirmName(name);
    if (!okName) { setBusy(false); setBusyLabel(''); setErr('Could not save your practice name. Check your connection and try again.'); return; }
    // Persist the full profile in one shot.
    setBusyLabel('Saving your preferences…');
    await updateOnboarding({
      first_name: firstName.trim(), last_name: lastName.trim(), country, phone: phone.trim(),
      persona, practice_type: ptype, practice_areas: areas, use_cases: uses,
      reading_type: fontType, reading_text: fontText,
      first_matter: matter.trim(), plan_interest: plan,
    });
    // Invites
    let report = { sent: 0, failed: [] };
    if (invites.length) { setBusyLabel(`Sending ${invites.length} invite${invites.length > 1 ? 's' : ''}…`); report = await sendInvites(); }
    setBusyLabel('Finishing…');
    const ok = await completeWizard();
    setBusy(false); setBusyLabel('');
    if (!ok) { setErr('We couldn’t finish setting up just now — please try again.'); return; }
    setInviteReport(report); setDone(true);
  };

  const skipSetup = async () => {
    setBusy(true); setBusyLabel('Skipping…');
    const ok = await completeWizard();
    setBusy(false); setBusyLabel('');
    if (ok) navigate('/start'); else setErr('Could not skip right now — please try again.');
  };

  if (done) {
    return (
      <div className="obw-overlay">
        <div className="obw-top">
          <div className="obw-brand"><BrandMark size={24} /> LexAmplify</div>
          <span className="obw-step-label">All set</span>
        </div>
        <div className="obw-body">
          <div className="obw-card obw-card--center">
            <div className="obw-done-mark">✓</div>
            <h1 className="obw-h1">You’re all set.</h1>
            <p className="obw-sub"><strong>{firm || 'Your practice'}</strong> is ready. {matter.trim() ? <>Next, open your first matter “{matter.trim()}”.</> : <>Next, create your first matter or add a client from the hub.</>}</p>
            {inviteReport && inviteReport.sent > 0 && (
              <div className="obw-note obw-note--ok">{inviteReport.sent} invite{inviteReport.sent > 1 ? 's' : ''} sent. They’ll join when they sign in with their email.</div>
            )}
            {inviteReport && inviteReport.failed.length > 0 && (
              <div className="obw-note obw-note--warn">
                {inviteReport.failed.length} invite{inviteReport.failed.length > 1 ? 's' : ''} didn’t go through:
                <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>{inviteReport.failed.map((f) => <li key={f.email}>{f.email} — {f.reason}</li>)}</ul>
              </div>
            )}
            <div className="obw-actions">
              {matter.trim()
                ? <button className="obw-btn" onClick={() => navigate('/matters')}>Create “{matter.trim()}” →</button>
                : <button className="obw-btn" onClick={() => navigate('/start')}>Go to my workspace →</button>}
              {matter.trim() && <button className="obw-link" onClick={() => navigate('/start')}>Skip for now</button>}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="obw-overlay">
      <div className="obw-top">
        <div className="obw-brand"><BrandMark size={24} /> LexAmplify</div>
        <button type="button" className="obw-link" onClick={skipSetup} disabled={busy} title="Finish setup later">Skip setup</button>
      </div>

      <div className="obw-body obw-body--scroll">
        <form className="obw-card obw-card--wide" onSubmit={(e) => { e.preventDefault(); finish(); }}>
          <div className="obw-eyebrow">Welcome</div>
          <h1 className="obw-h1">Set up your practice.</h1>
          <p className="obw-sub">A few details so LexAmplify fits the way you work. You can change any of this later in Settings.</p>

          {/* About you */}
          <section className="obw-section">
            <div className="obw-section-h">About you</div>
            <div className="obw-two">
              <div className="obw-field"><label className="obw-label">First name</label>
                <input className="obw-input" value={firstName} onChange={(e) => setFirstName(e.target.value)} placeholder="First name" maxLength={60} /></div>
              <div className="obw-field"><label className="obw-label">Last name</label>
                <input className="obw-input" value={lastName} onChange={(e) => setLastName(e.target.value)} placeholder="Last name" maxLength={60} /></div>
            </div>
            <div className="obw-two">
              <div className="obw-field"><label className="obw-label">Country</label>
                <select className="obw-select" value={country} onChange={(e) => setCountry(e.target.value)}>
                  {['India', 'United Kingdom', 'United States', 'UAE', 'Singapore', 'Australia', 'Canada', 'Other'].map((c) => <option key={c} value={c}>{c}</option>)}
                </select></div>
              <div className="obw-field"><label className="obw-label">Practice / chamber name</label>
                <input className="obw-input" value={firm} onChange={(e) => setFirm(e.target.value)} placeholder="e.g. Sharma & Associates" maxLength={120} />
                <div className="obw-hint">Your firm or company. Use your own name if you practise alone.</div></div>
            </div>
            <div className="obw-field"><label className="obw-label">Mobile number <span className="obw-opt">(optional)</span></label>
              <input className="obw-input" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" maxLength={20} /></div>
          </section>

          {/* Persona */}
          <section className="obw-section">
            <div className="obw-section-h">What best describes you?</div>
            <div className="obw-grid">
              {PERSONAS.map((p) => (
                <button type="button" key={p.v} className={`obw-tile ${persona === p.v ? 'sel' : ''}`} onClick={() => setPersona(p.v)}>
                  <div className="obw-tile-t">{p.t}</div><div className="obw-tile-s">{p.s}</div>
                </button>
              ))}
            </div>
          </section>

          {/* Firm size */}
          <section className="obw-section">
            <div className="obw-section-h">Where do you work?</div>
            <div className="obw-grid">
              {FIRM_SIZES.map((p) => (
                <button type="button" key={p.v} className={`obw-tile ${ptype === p.v ? 'sel' : ''}`} onClick={() => setPtype(p.v)}>
                  <div className="obw-tile-t">{p.t}</div><div className="obw-tile-s">{p.s}</div>
                </button>
              ))}
            </div>
          </section>

          {/* Practice areas */}
          <section className="obw-section">
            <div className="obw-section-h">What are your practice areas? <span className="obw-count">{areas.length}/{MAX_AREAS}</span></div>
            <div className="obw-chips">
              {AREAS.map((a) => (
                <button type="button" key={a} className={`obw-chip-sel ${areas.includes(a) ? 'on' : ''}`} onClick={() => toggleArea(a)}>{a}</button>
              ))}
            </div>
          </section>

          {/* Use cases */}
          <section className="obw-section">
            <div className="obw-section-h">What will you use LexAmplify for most?</div>
            <div className="obw-grid obw-grid--3">
              {USES.map((u) => (
                <button type="button" key={u.v} className={`obw-usecard ${uses.includes(u.v) ? 'sel' : ''}`} onClick={() => toggleUse(u.v)}>
                  <span className="obw-usecard-check">{uses.includes(u.v) ? '✓' : ''}</span>
                  <div className="obw-tile-t">{u.t}</div><div className="obw-tile-s">{u.s}</div>
                </button>
              ))}
            </div>
          </section>

          {/* Reading font */}
          <section className="obw-section">
            <div className="obw-section-h">Pick the font you’d like to read in</div>
            <div className="obw-font-row">
              <div className="obw-font-opts">
                {FONTS.map((f) => (
                  <button type="button" key={f.v} className={`obw-tile ${fontType === f.v ? 'sel' : ''}`} onClick={() => pickFont(f.v)}>
                    <div className="obw-tile-t">{f.t}</div><div className="obw-tile-s">{f.s}</div>
                  </button>
                ))}
              </div>
              <div className="obw-font-preview">
                <div className="obw-font-sizes">
                  {SIZES.map((s) => <button type="button" key={s.v} className={`obw-size ${fontText === s.v ? 'on' : ''}`} onClick={() => pickSize(s.v)}>{s.t}</button>)}
                </div>
                <p className="obw-preview-text">The appellant contends that the High Court erred in holding the arbitration clause inoperative merely because the agreement was insufficiently stamped.</p>
                <div className="obw-hint">Applies wherever you read long text — answers, chats and contracts.</div>
              </div>
            </div>
          </section>

          {/* First matter */}
          <section className="obw-section">
            <div className="obw-section-h">Your first matter <span className="obw-opt">(optional)</span></div>
            <div className="obw-field">
              <input className="obw-input" value={matter} onChange={(e) => setMatter(e.target.value)} placeholder="e.g. Sharma v. State of Maharashtra" maxLength={120} />
              <div className="obw-hint">Name the first case you want to open. We’ll take you there to finish creating it.</div>
            </div>
          </section>

          {/* Invite team */}
          <section className="obw-section">
            <div className="obw-section-h">Invite your team <span className="obw-opt">(optional)</span></div>
            <p className="obw-sub" style={{ marginTop: 0 }}>They join <strong>{firm || 'your practice'}</strong> the moment they sign in with their email — with the role you pick.</p>
            <div className="obw-invite-row">
              <div className="obw-field" style={{ margin: 0 }}><label className="obw-label">Email address</label>
                <input className="obw-input" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@firm.com"
                  onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), addInvite())} /></div>
              <div className="obw-field" style={{ margin: 0 }}><label className="obw-label">Role</label>
                <select className="obw-select" value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map((r) => <option key={r.v} value={r.v}>{r.label}</option>)}</select></div>
              <button type="button" className="obw-btn obw-btn--ghost" style={{ height: 48 }} onClick={addInvite}>Add</button>
            </div>
            <p className="obw-role-help">{ROLES.find((r) => r.v === role)?.help}</p>
            {invites.map((inv) => (
              <div className="obw-chip" key={inv.email}>
                <span>{inv.email}</span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span className="obw-chip-role">{ROLES.find((r) => r.v === inv.role)?.label}</span>
                  <button type="button" className="obw-chip-x" onClick={() => setInvites(invites.filter((i) => i.email !== inv.email))}>×</button>
                </span>
              </div>
            ))}
          </section>

          {/* Plan */}
          <section className="obw-section">
            <div className="obw-section-h">Choose a plan</div>
            <p className="obw-sub" style={{ marginTop: 0 }}>Start on Free and upgrade any time from Billing.</p>
            <div className="obw-grid obw-grid--4">
              {PLANS.map((p) => (
                <button type="button" key={p.v} className={`obw-plan ${plan === p.v ? 'sel' : ''}`} onClick={() => setPlan(p.v)}>
                  <div className="obw-plan-check">{plan === p.v ? '✓' : ''}</div>
                  <div className="obw-tile-t">{p.t}</div><div className="obw-tile-s">{p.s}</div>
                  <div className="obw-plan-note">{p.note}</div>
                </button>
              ))}
            </div>
          </section>

          {err && <div className="obw-err">{err}</div>}
          <div className="obw-actions obw-actions--sticky">
            <button type="submit" className="obw-btn" disabled={busy}>{busy ? (busyLabel || 'Working…') : 'Finish setup →'}</button>
            <button type="button" className="obw-link" onClick={skipSetup} disabled={busy}>Skip for now</button>
          </div>
        </form>
      </div>
    </div>
  );
}
