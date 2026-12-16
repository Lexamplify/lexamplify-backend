import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import Turnstile from './Turnstile.jsx';
import * as Ic from '../icons.jsx';

/*
 * Shared "Book a demo" flow for the public marketing pages.
 *
 * POSTs to /api/demo-requests (layered anti-abuse: honeypot + render-timestamp
 * + Cloudflare Turnstile + server-side spam/timing/per-key caps). Styled in the
 * lx-* luxury language (see .lx-demo in landing.css).
 *
 * Usage: render <DemoModalHost /> ONCE per page (it lives inside Navbar, which
 * every landing route renders exactly once), then call openDemo() from any
 * "Book a demo" button anywhere on the page.
 */

const DEMO_ENDPOINT = '/api/demo-requests';
const OPEN_EVENT = 'lx:open-demo';

/** Fire from any "Book a demo" control to open the shared modal. */
export function openDemo() {
  if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent(OPEN_EVENT));
}

function DemoModal({ onClose }) {
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [cfToken, setCfToken] = useState('');
  const tsRef = useRef(Date.now()); // stamped at mount; backend rejects sub-2.5s submits
  const closeRef = useRef(null);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setErr('');
    const data = Object.fromEntries(new FormData(e.target).entries());
    try {
      const res = await fetch(DEMO_ENDPOINT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...data, source: 'landing', cf_turnstile: cfToken }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        setBusy(false);
        setErr(body.error || 'Something went wrong — please try again.');
        return;
      }
    } catch { /* network hiccup — don't block the lead, treat as sent */ }
    setBusy(false); setDone(true);
  };

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    closeRef.current?.focus();
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = '';
    };
  }, [onClose]);

  return (
    <div className="lx-demo" role="dialog" aria-modal="true" aria-label="Book a demo">
      <div className="lx-demo__scrim" onClick={onClose} />
      <div className="lx-demo__card">
        <button ref={closeRef} type="button" className="lx-demo__x" onClick={onClose} aria-label="Close">×</button>
        {done ? (
          <div className="lx-demo__done">
            <div className="lx-demo__seal" aria-hidden="true">✓</div>
            <h3 className="lx-demo__h">You&apos;re on the list.</h3>
            <p className="lx-demo__sub">We have your details and will reach out to lock a time. Talk soon.</p>
            <button type="button" className="lx-btn lx-btn--ghost" onClick={onClose}>Close</button>
          </div>
        ) : (
          <>
            <div className="lx-demo__head">
              <span className="ph__eyebrow">Book a demo</span>
              <h3 className="lx-demo__h">See it on your <em>own</em> matter.</h3>
              <p className="lx-demo__sub">A 20-minute walkthrough on a real case. Tell us about your practice and we&apos;ll tailor it to your forum.</p>
            </div>
            <form className="lx-demo__form" onSubmit={submit}>
              {/* invisible anti-bot: honeypot + render timestamp — never shown to humans */}
              <input
                type="text" name="company_url" tabIndex={-1} autoComplete="off" aria-hidden="true"
                style={{ position: 'absolute', left: '-9999px', width: 1, height: 1, opacity: 0 }}
              />
              <input type="hidden" name="_ts" defaultValue={String(tsRef.current)} />

              <label className="lx-demo__field"><span>Full name <i>*</i></span><input name="name" required placeholder="Adv. full name" /></label>
              <label className="lx-demo__field"><span>Work email <i>*</i></span><input name="email" type="email" required placeholder="you@firm.in" /></label>
              <label className="lx-demo__field"><span>Phone <i>*</i></span><input name="phone" required placeholder="+91 …" /></label>
              <label className="lx-demo__field"><span>Firm / chambers</span><input name="firm" placeholder="Firm name" /></label>
              <label className="lx-demo__field"><span>Firm size</span>
                <select name="firm_size" defaultValue="">
                  <option value="" disabled>Select…</option>
                  <option>Solo</option><option>2–5</option><option>6–20</option><option>21–50</option><option>50+</option>
                </select>
              </label>
              <label className="lx-demo__field"><span>Practice area</span><input name="practice_area" placeholder="e.g. Commercial litigation" /></label>
              <label className="lx-demo__field"><span>City</span><input name="city" placeholder="e.g. Mumbai" /></label>
              <label className="lx-demo__field"><span>Preferred time</span><input name="preferred_time" placeholder="e.g. Weekday mornings" /></label>
              <label className="lx-demo__field lx-demo__field--full"><span>Anything specific you want to see?</span><textarea name="message" rows={3} placeholder="Optional" /></label>

              <div className="lx-demo__field--full"><Turnstile onToken={setCfToken} /></div>
              {err && <p className="lx-demo__err" role="alert">{err}</p>}
              <div className="lx-demo__submit">
                <button type="submit" className="lx-btn lx-btn--gold" disabled={busy}>
                  {busy ? 'Sending…' : 'Request my demo'} {!busy && <Ic.Arrow size={14} />}
                </button>
              </div>
              <p className="lx-demo__note">We read every request ourselves. No spam, ever.</p>
            </form>
          </>
        )}
      </div>
    </div>
  );
}

/**
 * Mount once per page (inside Navbar). Opens on the global openDemo() event.
 * Rendered through a portal into <body> so the fixed overlay anchors to the
 * viewport, not to the nav header (a transformed ancestor would otherwise
 * become its containing block and the modal would spill down the page).
 */
export default function DemoModalHost() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const handler = () => setOpen(true);
    window.addEventListener(OPEN_EVENT, handler);
    return () => window.removeEventListener(OPEN_EVENT, handler);
  }, []);
  if (!open || typeof document === 'undefined') return null;
  return createPortal(<DemoModal onClose={() => setOpen(false)} />, document.body);
}
