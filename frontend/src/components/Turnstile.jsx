import { useEffect, useRef } from 'react';

/*
 * Cloudflare Turnstile widget (explicit render) for public forms.
 *
 * TO ENABLE: paste your Cloudflare Turnstile **Site Key** below. While it is
 * empty the component renders nothing and submits no token — the invisible
 * anti-bot layers (honeypot/timing/spam/per-key caps) still run server-side, so
 * leaving this off changes nothing. Turn it on here AND set TURNSTILE_SECRET on
 * the backend; deploy the frontend first so real users are already sending a
 * token before the backend starts requiring one.
 */
export const TURNSTILE_SITEKEY = '0x4AAAAAAGd35S4e6hMe9pRm'; // Cloudflare Turnstile SITE key (public); '' = disabled

let _scriptPromise = null;
function loadTurnstile() {
  if (typeof window !== 'undefined' && window.turnstile) return Promise.resolve();
  if (_scriptPromise) return _scriptPromise;
  _scriptPromise = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    s.async = true;
    s.defer = true;
    s.onload = resolve;
    s.onerror = reject;
    document.head.appendChild(s);
  });
  return _scriptPromise;
}

/** Renders the widget and reports the token via onToken (''/token/expired). */
export default function Turnstile({ onToken }) {
  const boxRef = useRef(null);
  const widgetRef = useRef(null);

  useEffect(() => {
    if (!TURNSTILE_SITEKEY) return undefined;
    let cancelled = false;
    loadTurnstile()
      .then(() => {
        if (cancelled || !boxRef.current || !window.turnstile) return;
        widgetRef.current = window.turnstile.render(boxRef.current, {
          sitekey: TURNSTILE_SITEKEY,
          callback: (t) => onToken(t),
          'expired-callback': () => onToken(''),
          'error-callback': () => onToken(''),
        });
      })
      .catch(() => { /* Cloudflare unreachable — backend fails open, don't block */ });
    return () => {
      cancelled = true;
      try {
        if (widgetRef.current && window.turnstile) window.turnstile.remove(widgetRef.current);
      } catch { /* widget already gone */ }
    };
  }, [onToken]);

  if (!TURNSTILE_SITEKEY) return null;
  return <div ref={boxRef} className="cf-turnstile" style={{ marginTop: 6 }} />;
}
