import { useEffect, useState } from 'react';

/**
 * App-wide upgrade prompt. Listens for the `lx:plan-limit` window event that
 * authFetch.js dispatches whenever the backend returns a 402 plan-limit on any
 * /api/* call (hitting a matters/clients/members/AI-actions cap). Shows what
 * was hit and routes to the Billing tab. Mounted once, in the Shell.
 */
export default function UpgradeModal() {
  const [info, setInfo] = useState(null); // the plan_limit payload, or null

  useEffect(() => {
    const onLimit = (e) => setInfo(e.detail || {});
    window.addEventListener('lx:plan-limit', onLimit);
    return () => window.removeEventListener('lx:plan-limit', onLimit);
  }, []);

  useEffect(() => {
    if (!info) return undefined;
    const onKey = (e) => e.key === 'Escape' && setInfo(null);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [info]);

  if (!info) return null;

  const label = info.label || info.feature || 'this feature';
  const message = info.message
    || `You've reached your plan's limit${info.limit != null ? ` of ${info.limit}` : ''}. Upgrade to add more.`;
  const nextPlan = info.plan === 'free' ? 'Pro' : 'Firm';

  const goBilling = () => {
    setInfo(null);
    window.location.hash = '#/settings#billing';
  };

  return (
    <div className="lxup-scrim" onMouseDown={(e) => e.target === e.currentTarget && setInfo(null)}>
      <div className="lxup" role="dialog" aria-modal="true" aria-labelledby="lxup-title">
        <div className="lxup__badge" aria-hidden="true">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 2l2.4 6.9H21l-5.3 4 2 6.6L12 15.8 6.3 19.5l2-6.6L3 8.9h6.6z" />
          </svg>
        </div>
        <h3 id="lxup-title">Upgrade to {nextPlan}</h3>
        <p>{message}</p>
        {info.limit != null && info.current != null && (
          <div className="lxup__meter">
            <div className="lxup__meter-bar"><span style={{ width: '100%' }} /></div>
            <div className="lxup__meter-txt">{info.current} of {info.limit} {label} used</div>
          </div>
        )}
        <div className="lxup__actions">
          <button className="lxup__btn" onClick={() => setInfo(null)}>Not now</button>
          <button className="lxup__btn lxup__btn--primary" onClick={goBilling}>See plans</button>
        </div>
      </div>

      <style>{`
        .lxup-scrim { position: fixed; inset: 0; background: rgba(20,19,16,.5); z-index: 1200; display: grid; place-items: center; padding: 20px; }
        .lxup { background: var(--paper, #fff); border: 1px solid var(--rule, #DDE3EC); border-radius: 18px; width: min(420px, 100%); padding: 28px; text-align: center; box-shadow: 0 40px 90px -30px rgba(0,0,0,.4); }
        .lxup__badge { width: 52px; height: 52px; margin: 0 auto 14px; border-radius: 14px; display: grid; place-items: center; background: rgba(37,99,201,.1); color: var(--accent, #2563C9); }
        .lxup h3 { margin: 0 0 8px; font-family: var(--font-serif, 'Playfair Display', serif); font-size: 22px; font-weight: 600; color: var(--ink, #141C2B); }
        .lxup p { margin: 0 0 18px; color: var(--muted, #697487); font-size: 14.5px; line-height: 1.6; }
        .lxup__meter { margin: 0 0 20px; }
        .lxup__meter-bar { height: 8px; border-radius: 999px; background: var(--bg, #F4F6F8); overflow: hidden; }
        .lxup__meter-bar span { display: block; height: 100%; background: var(--accent, #2563C9); border-radius: 999px; }
        .lxup__meter-txt { margin-top: 7px; font-size: 12px; color: var(--muted, #697487); }
        .lxup__actions { display: flex; gap: 10px; }
        .lxup__btn { flex: 1; padding: 11px 16px; border-radius: 11px; font-size: 14px; font-weight: 600; cursor: pointer; border: 1px solid var(--rule, #DDE3EC); background: var(--paper, #fff); color: var(--ink, #141C2B); }
        .lxup__btn:hover { border-color: var(--ink, #141C2B); }
        .lxup__btn--primary { background: var(--accent, #2563C9); color: #fff; border-color: var(--accent, #2563C9); }
        .lxup__btn--primary:hover { filter: brightness(.96); }
      `}</style>
    </div>
  );
}
