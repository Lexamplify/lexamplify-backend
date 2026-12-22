import { useState, useRef } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import * as Ic from '../icons.jsx';
import BrandMark from '../components/BrandMark.jsx';
import { useAuth } from '../context/AuthContext.jsx';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

/* One inline, field-level error message. Rendered directly under its input and
   wired to the input via aria-describedby so screen readers announce it. */
function FieldErr({ id, msg }) {
  if (!msg) return null;
  return (
    <span id={id} role="alert" style={{ display: 'block', marginTop: 5, fontSize: 12.5, lineHeight: 1.4, color: 'var(--risk)' }}>
      {msg}
    </span>
  );
}

/* Decorative motion for the dark left panel of /signup.
   Metaphor: opening a new chambers — a quill writing a signature,
   with the quill tip following the pen stroke in real time. */
function AuthMotion() {
  return (
    <div className="auth__motion" aria-hidden="true">
      <span className="auth__orb auth__orb--signup-0" />
      <span className="auth__orb auth__orb--signup-1" />
      <span className="auth__orb auth__orb--signup-2" />
      <span className="auth__scribe" />
      {/* Opening doors motif — two tall panels that swing open on load */}
      <div className="auth__doors">
        <span className="auth__door auth__door--l" />
        <span className="auth__door auth__door--r" />
      </div>
      {/* A quill signing — SVG offset-path puts the quill tip on the pen stroke */}
      <svg className="auth__quill" viewBox="0 0 600 180">
        <path id="quillPath" d="M 20 110 Q 140 50, 260 100 T 500 76 Q 560 60, 580 94" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" opacity=".95" />
        {/* Quill glyph that travels along the pen stroke */}
        <g className="auth__quill-tip" stroke="currentColor" fill="currentColor" strokeWidth="1.5" strokeLinecap="round">
          <line x1="0" y1="0" x2="16" y2="-28" />
          <path d="M 14 -32 L 22 -40 L 20 -24 Z" strokeLinejoin="round" />
        </g>
      </svg>
    </div>
  );
}

/*
 * Signup page — matches Login's auth shell exactly, uses the same luxury palette.
 * Posts to /api/auth/register, which issues an HttpOnly session cookie on 201,
 * so a successful signup auto-signs-in and lands on /.
 */
export default function Signup() {
  const navigate = useNavigate();
  const { refreshSession } = useAuth();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [phone, setPhone] = useState('');
  const [accept, setAccept] = useState(false);
  const [error, setError] = useState('');
  const [fieldErr, setFieldErr] = useState({});
  const [busy, setBusy] = useState(false);
  const refs = { name: useRef(null), email: useRef(null), phone: useRef(null), password: useRef(null), confirm: useRef(null) };

  // Clear a single field's error the moment the user starts correcting it,
  // so stale red text never lingers under a field they're actively fixing.
  const clearErr = (field) => setFieldErr((p) => (p[field] ? { ...p, [field]: '' } : p));

  const validate = () => {
    const fe = {};
    if (!name.trim()) fe.name = 'Enter your full name.';
    if (!email.trim()) fe.email = 'Enter your work email.';
    else if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) fe.email = 'Enter a valid email address (e.g. you@firm.com).';
    if (phone.trim() && !/^\+?\d[\d\s-]{7,14}$/.test(phone.trim())) fe.phone = 'Enter a valid mobile number, or leave it blank.';
    if (!password) fe.password = 'Choose a password.';
    else if (password.length < 8) fe.password = 'Password must be at least 8 characters.';
    if (!confirm) fe.confirm = 'Re-enter your password.';
    else if (password && password !== confirm) fe.confirm = 'The two passwords do not match.';
    if (!accept) fe.accept = 'Please accept the terms to create an account.';
    return fe;
  };

  const onSubmit = async (e) => {
    e.preventDefault();
    setError('');
    const fe = validate();
    setFieldErr(fe);
    if (Object.keys(fe).length) {
      // Focus the first field with a problem so the person lands right on it.
      const order = ['name', 'email', 'phone', 'password', 'confirm'];
      const first = order.find((k) => fe[k]);
      if (first && refs[first]?.current) refs[first].current.focus();
      return;
    }

    setBusy(true);
    try {
      const body = { name: name.trim(), email: email.trim(), password };
      if (phone.trim()) body.phone = phone.trim();
      try { const rc = localStorage.getItem('lx_ref_code'); if (rc) body.ref_code = rc; } catch { /* ignore */ }
      const res = await fetch(`${API_BASE}/api/auth/register`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(
          data.error || data.message ||
          (res.status === 409 ? 'An account with this email already exists. Sign in instead.' :
           res.status >= 500 ? 'Something went wrong on our side. Please try again.' :
           'Could not create your account. Please check the details.')
        );
      }
      await refreshSession();
      navigate('/', { replace: true });
    } catch (err) {
      setError(err.message || 'Could not create your account. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <div className="auth__brand">
        <div className="auth__glow" />
        <AuthMotion seed="signup" />
        <Link to="/" className="auth__back">
          <span aria-hidden="true">←</span> Back to home
        </Link>
        <div style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 12 }}>
          <div className="rail__mono" style={{ borderColor: 'rgba(176,141,87,.55)' }}><BrandMark size={22} /></div>
          <span style={{ fontFamily: 'var(--font-serif)', fontSize: 20, fontWeight: 600 }}>Lexamplify</span>
        </div>
        <div style={{ position: 'relative' }}>
          <h1 style={{ fontFamily: 'var(--font-serif)', fontWeight: 500, fontSize: 'clamp(28px, 3.2vw, 42px)', lineHeight: 1.12, marginBottom: 18, color: '#F2F5FB', textShadow: '0 2px 24px rgba(0,0,0,.45)' }}>
            Open your chambers<br />in under five minutes.
          </h1>
          <p style={{ color: 'var(--rail-muted)', fontSize: 15, lineHeight: 1.7, maxWidth: 420 }}>
            Free to start. Add team members and matters when you&apos;re ready.
            Nothing to install. Your data stays in India.
          </p>
        </div>
        <div style={{ position: 'relative', display: 'flex', gap: 22, color: 'var(--rail-muted)', fontSize: 12.5 }}>
          <span>SOC 2 Type II</span><span>DPDP compliant</span><span>Data stays in India</span>
        </div>
      </div>

      <div className="auth__panel">
        <div className="auth__card">
          <h2 style={{ fontFamily: 'var(--font-serif)', fontSize: 28 }}>Create your account</h2>
          <p className="lx-muted" style={{ marginTop: 6, marginBottom: 28 }}>Start your chambers on Lexamplify.</p>

          {/* Native Google SSO button removed: Google is not configured on this
              environment (auth runs through Clerk). Showing it only dead-ended
              users with "Google SSO is not configured". Re-enable by wiring a
              Clerk Google social connection, not this native /sso route. */}

          {error && (
            <div role="alert" style={{ marginBottom: 14, padding: '10px 13px', borderRadius: 10, fontSize: 13.5, lineHeight: 1.45,
              background: 'color-mix(in srgb, var(--risk) 10%, transparent)', color: 'var(--risk)', border: '1px solid color-mix(in srgb, var(--risk) 30%, transparent)' }}>
              {error}
            </div>
          )}

          {/* noValidate: our per-field validation is the single source of truth,
              so the browser's native bubbles don't pre-empt or double up on the
              inline messages (otherwise a bad email shows a native popup instead
              of our styled, consistent field error). */}
          <form onSubmit={onSubmit} noValidate>
            <div style={{ marginBottom: 14 }}>
              <label className="lbl">Full name</label>
              <input ref={refs.name} className="inp" type="text" autoComplete="name" placeholder="e.g. Priya Mehta"
                value={name} onChange={(e) => { setName(e.target.value); clearErr('name'); }} disabled={busy} maxLength={120}
                aria-invalid={!!fieldErr.name} aria-describedby={fieldErr.name ? 'err-name' : undefined}
                style={fieldErr.name ? { borderColor: 'var(--risk)' } : undefined} />
              <FieldErr id="err-name" msg={fieldErr.name} />
            </div>
            <div style={{ marginBottom: 14 }}>
              <label className="lbl">Work email</label>
              <input ref={refs.email} className="inp" type="email" autoComplete="email" placeholder="you@chambers.in"
                value={email} onChange={(e) => { setEmail(e.target.value); clearErr('email'); }} disabled={busy} maxLength={120}
                aria-invalid={!!fieldErr.email} aria-describedby={fieldErr.email ? 'err-email' : undefined}
                style={fieldErr.email ? { borderColor: 'var(--risk)' } : undefined} />
              <FieldErr id="err-email" msg={fieldErr.email} />
            </div>
            <div style={{ marginBottom: 14 }}>
              <label className="lbl">Mobile <span className="lx-muted" style={{ fontWeight: 400, fontSize: 12 }}>— optional</span></label>
              <input ref={refs.phone} className="inp" type="tel" inputMode="numeric" autoComplete="tel" placeholder="10-digit Indian mobile"
                value={phone} onChange={(e) => { setPhone(e.target.value); clearErr('phone'); }} disabled={busy} maxLength={15}
                aria-invalid={!!fieldErr.phone} aria-describedby={fieldErr.phone ? 'err-phone' : undefined}
                style={fieldErr.phone ? { borderColor: 'var(--risk)' } : undefined} />
              <FieldErr id="err-phone" msg={fieldErr.phone} />
            </div>
            <div style={{ marginBottom: 14 }}>
              <label className="lbl">Password <span className="lx-muted" style={{ fontWeight: 400, fontSize: 12 }}>— at least 8 characters</span></label>
              <input ref={refs.password} className="inp" type="password" autoComplete="new-password" placeholder="••••••••"
                value={password} onChange={(e) => { setPassword(e.target.value); clearErr('password'); if (confirm) clearErr('confirm'); }} disabled={busy}
                aria-invalid={!!fieldErr.password} aria-describedby={fieldErr.password ? 'err-password' : undefined}
                style={fieldErr.password ? { borderColor: 'var(--risk)' } : undefined} />
              <FieldErr id="err-password" msg={fieldErr.password} />
            </div>
            <div style={{ marginBottom: 14 }}>
              <label className="lbl">Confirm password</label>
              <input ref={refs.confirm} className="inp" type="password" autoComplete="new-password" placeholder="••••••••"
                value={confirm} onChange={(e) => { setConfirm(e.target.value); clearErr('confirm'); }} disabled={busy}
                aria-invalid={!!fieldErr.confirm} aria-describedby={fieldErr.confirm ? 'err-confirm' : undefined}
                style={fieldErr.confirm ? { borderColor: 'var(--risk)' } : undefined} />
              <FieldErr id="err-confirm" msg={fieldErr.confirm} />
            </div>
            <label style={{ display: 'flex', alignItems: 'flex-start', gap: 10, fontSize: 13, color: 'var(--ink-soft)', marginBottom: fieldErr.accept ? 6 : 22, lineHeight: 1.55 }}>
              <input type="checkbox" checked={accept} onChange={(e) => { setAccept(e.target.checked); clearErr('accept'); }} style={{ marginTop: 3 }} disabled={busy} />
              <span>I agree to Lexamplify&apos;s terms of service and privacy policy. I understand my data is stored in India.</span>
            </label>
            {fieldErr.accept && <div style={{ marginBottom: 22 }}><FieldErr id="err-accept" msg={fieldErr.accept} /></div>}
            <button type="submit" disabled={busy} className="lx-btn lx-btn--primary" style={{ width: '100%', height: 48, opacity: busy ? 0.7 : 1 }}>
              {busy ? 'Creating your account…' : <>Create account <Ic.Arrow size={15} /></>}
            </button>
          </form>
          <p className="lx-muted" style={{ textAlign: 'center', marginTop: 22, fontSize: 13 }}>
            Already have an account? <Link to="/login" className="link-underline" style={{ color: 'var(--accent-ink)' }}>Sign in</Link>
          </p>
        </div>
      </div>
    </div>
  );
}
