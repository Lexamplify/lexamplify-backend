import { useEffect, useState } from 'react';
import '../styles/referrals.css';

// In-app referral tracker. Reads /api/referrals/me and shows the member's link,
// share buttons, funnel, rewards, and (Program B) milestone progress.
const BASE = import.meta.env.VITE_API_BASE_URL || '';

const SHARE_TEXT =
  'I use LexAmplify — AI contract review & drafting built for Indian advocates. ' +
  'Start a 14-day free trial (no card) with my link:';

export default function Rewards() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState('');

  useEffect(() => {
    let alive = true;
    fetch(`${BASE}/api/referrals/me`)
      .then((r) => r.json())
      .then((d) => { if (alive) { setData(d); setLoading(false); } })
      .catch((e) => { if (alive) { setErr(e.message || 'Could not load'); setLoading(false); } });
    return () => { alive = false; };
  }, []);

  const link = data?.link || '';
  const flash = (m) => { setToast(m); setTimeout(() => setToast(''), 1800); };
  const copy = async () => {
    try { await navigator.clipboard.writeText(link); flash('Link copied'); } catch { flash('Copy failed'); }
  };
  const share = {
    whatsapp: `https://wa.me/?text=${encodeURIComponent(`${SHARE_TEXT} ${link}`)}`,
    email: `mailto:?subject=${encodeURIComponent('Try LexAmplify')}&body=${encodeURIComponent(`${SHARE_TEXT}\n\n${link}`)}`,
    linkedin: `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(link)}`,
  };

  if (loading) return <div className="rf-wrap"><p className="rf-head">Loading your referrals…</p></div>;

  if (data && data.enabled === false) {
    return (
      <div className="rf-wrap">
        <div className="rf-head"><h1>Refer &amp; earn</h1></div>
        <div className="rf-off">The referral program isn’t live yet — it opens for the New Year. Check back soon.</div>
      </div>
    );
  }

  const f = data?.funnel || {};
  const r = data?.rewards || {};
  const m = data?.milestone;

  return (
    <div className="rf-wrap">
      <div className="rf-head">
        <h1>Refer &amp; earn</h1>
        <p>Share LexAmplify with colleagues. When they start, you both get rewarded.</p>
      </div>
      {err && <div className="rf-off">{err}</div>}

      <div className="rf-linkcard">
        <div className="rf-linkcard__label">Your referral link</div>
        <div className="rf-linkrow">
          <div className="rf-link">{link || '—'}</div>
          <button className="rf-btn" onClick={copy}>Copy link</button>
        </div>
        <div className="rf-share">
          <a className="rf-chip" href={share.whatsapp} target="_blank" rel="noreferrer">WhatsApp</a>
          <a className="rf-chip" href={share.email}>Email</a>
          <a className="rf-chip" href={share.linkedin} target="_blank" rel="noreferrer">LinkedIn</a>
          <button className="rf-chip" onClick={copy}>Copy</button>
        </div>
      </div>

      <div className="rf-grid">
        <div className="rf-stat"><div className="rf-stat__n">{f.invited ?? 0}</div><div className="rf-stat__l">Invited</div></div>
        <div className="rf-stat"><div className="rf-stat__n">{f.signed_up ?? 0}</div><div className="rf-stat__l">Signed up</div></div>
        <div className="rf-stat"><div className="rf-stat__n">{f.activated ?? 0}</div><div className="rf-stat__l">Activated</div></div>
        <div className="rf-stat"><div className="rf-stat__n">{f.paid ?? 0}</div><div className="rf-stat__l">Subscribed</div></div>
      </div>

      {m && m.next_tier != null && (
        <div className="rf-card">
          <div className="rf-card__t">Milestone progress</div>
          <div className="rf-progress">
            <div className="rf-progress__fill" style={{ width: `${Math.min(100, Math.round(100 * (m.qualified || 0) / (m.next_tier || 1)))}%` }} />
          </div>
          <p style={{ color: 'var(--rf-muted)', fontSize: 14, margin: '10px 0 0' }}>
            {m.to_next > 0
              ? <>You’re <strong>{m.to_next}</strong> referral{m.to_next === 1 ? '' : 's'} away from the next reward tier.</>
              : <>You’ve reached the top tier — thank you!</>}
          </p>
          {m.ladder && (
            <div className="rf-ladder">
              {Object.keys(m.ladder).map((k) => {
                const tier = m.ladder[k];
                const done = (m.qualified || 0) >= Number(k);
                return (
                  <div key={k} className={`rf-tier ${done ? 'is-done' : ''}`}>
                    <div className="rf-tier__n">{k} referral{Number(k) === 1 ? '' : 's'}</div>
                    <div className="rf-tier__r">{tier.months ? `${tier.months} mo free` : ''}{tier.note ? ` · ${tier.note}` : ''}</div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      <div className="rf-card">
        <div className="rf-card__t">Your rewards</div>
        {/* "earned" is the total the advocate has won. Credit is applied to the
            account automatically, which moves it out of `unlocked` into
            `applied` - showing only `unlocked` made a rewarded advocate read
            "Free months earned 0" next to their badges. */}
        <div className="rf-reward-row">
          <span>Free months earned</span>
          <strong>{(r.credit_months_unlocked ?? 0) + (r.credit_months_applied ?? 0)}</strong>
        </div>
        <div className="rf-reward-row"><span>Added to your account</span><strong>{r.credit_months_applied ?? 0}</strong></div>
        {(r.credit_months_unlocked ?? 0) > 0 && (
          <div className="rf-reward-row"><span>Waiting to be applied</span><strong>{r.credit_months_unlocked}</strong></div>
        )}
        {(r.cash_pending > 0 || r.cash_paid > 0) && (
          <>
            <div className="rf-reward-row"><span>Cash pending</span><strong>₹{(r.cash_pending ?? 0).toLocaleString()}</strong></div>
            <div className="rf-reward-row"><span>Cash paid</span><strong>₹{(r.cash_paid ?? 0).toLocaleString()}</strong></div>
          </>
        )}
        {(r.badges?.length > 0 || r.perks?.length > 0) && (
          <div style={{ marginTop: 14 }} className="rf-badges">
            {(r.badges || []).map((b) => <span key={b} className="rf-badge">{String(b).replace(/_/g, ' ')}</span>)}
            {(r.perks || []).map((p) => <span key={p} className="rf-badge">{String(p).replace(/_/g, ' ')}</span>)}
          </div>
        )}
      </div>

      {toast && <div className="rf-toast">{toast}</div>}
    </div>
  );
}
