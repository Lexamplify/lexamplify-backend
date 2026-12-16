import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import * as Ic from '../icons.jsx';
import BrandMark from '../components/BrandMark.jsx';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

// Reads the reset token from the pre-hash query (?resetToken=…), set by the
// reset-password email link (/login?resetToken=…).
function readResetToken() {
  try { return new URLSearchParams(window.location.search).get('resetToken') || ''; }
  catch { return ''; }
}

const card = { fontFamily: 'var(--font-serif)', fontSize: 28 };
const errBox = {
  marginBottom: 14, padding: '10px 13px', borderRadius: 10, fontSize: 13.5, lineHeight: 1.45,
  background: 'color-mix(in srgb, var(--risk) 10%, transparent)', color: 'var(--risk)',
  border: '1px solid color-mix(in srgb, var(--risk) 30%, transparent)',
};
const okBox = {
  marginBottom: 14, padding: '10px 13px', borderRadius: 10, fontSize: 13.5, lineHeight: 1.5,
  background: 'color-mix(in srgb, var(--ok) 12%, transparent)', color: 'var(--ok)',
  border: '1px solid color-mix(in srgb, var(--ok) 30%, transparent)',
};

export default function ForgotPassword() {
  const navigate = useNavigate();
  const token = readResetToken();          // present → reset mode; absent → request mode
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sent, setSent] = useState(false);
  const [done, setDone] = useState(false);

  const requestReset = async (e) => {
    e.preventDefault();
    setError('');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) { setError('Enter a valid email address.'); return; }
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/forgot-password`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        // Send our own origin so the emailed link points back to the exact host
        // the user is on (the backend still validates it against its allow-list).
        body: JSON.stringify({ email: email.trim().toLowerCase(), frontend_origin: window.location.origin }),
      });
      if (!res.ok && res.status >= 500) throw new Error('Something went wrong on our side. Please try again.');
      setSent(true);   // backend returns a generic message either way (no account enumeration)
    } catch (err) {
      setError(err.message || 'Could not send the reset link. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  const submitReset = async (e) => {
    e.preventDefault();
    setError('');
    if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
    if (password !== confirm) { setError('The two passwords do not match.'); return; }
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/reset-password`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || data.message || 'This reset link is invalid or has expired. Request a new one.');
      setDone(true);
      setTimeout(() => navigate('/login', { replace: true }), 1600);
    } catch (err) {
      setError(err.message || 'Could not reset your password. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <div className="auth__brand">
        <div className="auth__glow" />
        <Link to="/login" className="auth__back"><span aria-hidden="true">←</span> Back to sign in</Link>
        <div style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 12 }}>
          <div className="rail__mono" style={{ borderColor: 'rgba(176,141,87,.55)' }}><BrandMark size={22} /></div>
          <span style={{ fontFamily: 'var(--font-serif)', fontSize: 20, fontWeight: 600 }}>Lexamplify</span>
        </div>
        <div style={{ position: 'relative' }}>
          <h1 style={{ fontFamily: 'var(--font-serif)', fontWeight: 500, fontSize: 'clamp(28px, 3.2vw, 42px)', lineHeight: 1.12, marginBottom: 18, color: '#F2F5FB' }}>
            {token ? 'Choose a new password.' : 'Reset your password.'}
          </h1>
          <p style={{ color: 'var(--rail-muted)', fontSize: 15, lineHeight: 1.7, maxWidth: 420 }}>
            {token ? 'Set a new password for your chambers and you’ll be back in.' : 'We’ll email you a secure link to set a new one.'}
          </p>
        </div>
      </div>

      <div className="auth__panel">
        <div className="auth__card">
          {/* ── Reset mode (token present) ────────────────────────────── */}
          {token ? (
            done ? (
              <>
                <h2 style={card}>Password updated</h2>
                <p className="lx-muted" style={{ marginTop: 6 }}>Taking you to sign in…</p>
              </>
            ) : (
              <>
                <h2 style={card}>New password</h2>
                <p className="lx-muted" style={{ marginTop: 6, marginBottom: 24 }}>Set a new password for your account.</p>
                {error && <div role="alert" style={errBox}>{error}</div>}
                <form onSubmit={submitReset}>
                  <div style={{ marginBottom: 14 }}>
                    <label className="lbl">New password</label>
                    <input className="inp" type="password" autoComplete="new-password" placeholder="••••••••"
                      value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} />
                  </div>
                  <div style={{ marginBottom: 22 }}>
                    <label className="lbl">Confirm password</label>
                    <input className="inp" type="password" autoComplete="new-password" placeholder="••••••••"
                      value={confirm} onChange={(e) => setConfirm(e.target.value)} disabled={busy} />
                  </div>
                  <button type="submit" disabled={busy} className="lx-btn lx-btn--primary" style={{ width: '100%', height: 48, opacity: busy ? 0.7 : 1 }}>
                    {busy ? 'Updating…' : <>Update password <Ic.Arrow size={15} /></>}
                  </button>
                </form>
              </>
            )
          ) : (
            /* ── Request mode (no token) ─────────────────────────────── */
            sent ? (
              <>
                <h2 style={card}>Check your email</h2>
                <p className="lx-muted" style={{ marginTop: 10, lineHeight: 1.6 }}>
                  If an account exists for <strong>{email.trim().toLowerCase()}</strong>, we’ve sent a link to reset your password.
                  It may take a minute to arrive — check your spam folder too.
                </p>
                <Link to="/login" className="lx-btn lx-btn--ghost" style={{ width: '100%', height: 46, marginTop: 22, display: 'flex', alignItems: 'center', justifyContent: 'center', textDecoration: 'none' }}>
                  Back to sign in
                </Link>
              </>
            ) : (
              <>
                <h2 style={card}>Forgot password</h2>
                <p className="lx-muted" style={{ marginTop: 6, marginBottom: 24 }}>Enter your email and we’ll send a reset link.</p>
                {error && <div role="alert" style={errBox}>{error}</div>}
                <form onSubmit={requestReset}>
                  <div style={{ marginBottom: 22 }}>
                    <label className="lbl">Email</label>
                    <input className="inp" type="email" autoComplete="email" placeholder="you@chambers.in"
                      value={email} onChange={(e) => setEmail(e.target.value)} disabled={busy} autoFocus />
                  </div>
                  <button type="submit" disabled={busy} className="lx-btn lx-btn--primary" style={{ width: '100%', height: 48, opacity: busy ? 0.7 : 1 }}>
                    {busy ? 'Sending…' : <>Send reset link <Ic.Arrow size={15} /></>}
                  </button>
                </form>
                <p className="lx-muted" style={{ textAlign: 'center', marginTop: 22, fontSize: 13 }}>
                  Remembered it? <Link to="/login" className="link-underline" style={{ color: 'var(--accent-ink)' }}>Sign in</Link>
                </p>
              </>
            )
          )}
        </div>
      </div>
    </div>
  );
}
