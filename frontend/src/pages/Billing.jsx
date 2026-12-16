import { useState, useEffect, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import * as Api from '../services/subscriptionApi.js';

const inr = (n) => {
  const v = Number(n || 0);
  return '₹' + (v % 1 ? v.toLocaleString('en-IN', { minimumFractionDigits: 2 }) : v.toLocaleString('en-IN'));
};

// Indian GST state / UT codes — the buyer's place of supply. Delhi (07) matches
// the seller's state, so the invoice splits CGST+SGST; any other state is IGST.
const STATES = [
  ['01', 'Jammu & Kashmir'], ['02', 'Himachal Pradesh'], ['03', 'Punjab'], ['04', 'Chandigarh'],
  ['05', 'Uttarakhand'], ['06', 'Haryana'], ['07', 'Delhi'], ['08', 'Rajasthan'],
  ['09', 'Uttar Pradesh'], ['10', 'Bihar'], ['11', 'Sikkim'], ['12', 'Arunachal Pradesh'],
  ['13', 'Nagaland'], ['14', 'Manipur'], ['15', 'Mizoram'], ['16', 'Tripura'],
  ['17', 'Meghalaya'], ['18', 'Assam'], ['19', 'West Bengal'], ['20', 'Jharkhand'],
  ['21', 'Odisha'], ['22', 'Chhattisgarh'], ['23', 'Madhya Pradesh'], ['24', 'Gujarat'],
  ['26', 'Dadra & Nagar Haveli and Daman & Diu'], ['27', 'Maharashtra'], ['29', 'Karnataka'],
  ['30', 'Goa'], ['31', 'Lakshadweep'], ['32', 'Kerala'], ['33', 'Tamil Nadu'],
  ['34', 'Puducherry'], ['35', 'Andaman & Nicobar Islands'], ['36', 'Telangana'],
  ['37', 'Andhra Pradesh'], ['38', 'Ladakh'], ['97', 'Other Territory'],
];

function StatusBanner({ kind, children, onClose }) {
  const bg = kind === 'success' ? 'var(--lx-gold-tint, #e8f7e8)'
    : kind === 'error' ? 'color-mix(in srgb, #d92d20 10%, transparent)'
    : 'var(--bg-soft, #f4f6f8)';
  const bd = kind === 'success' ? 'var(--accent)' : kind === 'error' ? '#d92d20' : 'var(--rule)';
  return (
    <div className="lx-between" style={{ background: bg, border: `1px solid ${bd}`, borderRadius: 12, padding: '14px 16px', marginBottom: 20 }}>
      <div style={{ color: 'var(--ink)', fontSize: 14 }}>{children}</div>
      {onClose && <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={onClose}>Dismiss</button>}
    </div>
  );
}

export default function Billing() {
  const [data, setData] = useState(null);
  const [status, setStatus] = useState(null);
  const [period, setPeriod] = useState('monthly');
  const [autopay, setAutopay] = useState(true);
  const [stateCode, setStateCode] = useState('');
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const [params, setParams] = useSearchParams();
  const returnStatus = params.get('status');

  const load = useCallback(async () => {
    try {
      const [plans, st] = await Promise.all([Api.getPlans(), Api.getStatus().catch(() => null)]);
      setData(plans);
      setStatus(st);
    } catch (e) { setErr(e.message); }
  }, []);

  useEffect(() => { load(); }, [load]);

  // Fire a GA4 `purchase` conversion when PayU redirects back on success.
  // Guarded by txnid in sessionStorage so a page refresh can't double-count.
  useEffect(() => {
    if (returnStatus !== 'success') return;
    const txnid = params.get('txnid') || '';
    const amount = Number(params.get('amount') || 0) || undefined;
    const plan = params.get('plan') || '';
    const prd = params.get('period') || 'monthly';
    const key = 'lex_purchase_' + (txnid || 'natxn');
    try { if (sessionStorage.getItem(key)) return; sessionStorage.setItem(key, '1'); } catch { /* noop */ }
    try {
      window.dataLayer = window.dataLayer || [];
      window.dataLayer.push({ ecommerce: null }); // clear any previous ecommerce object (GA4 best practice)
      window.dataLayer.push({
        event: 'purchase',
        ecommerce: {
          transaction_id: txnid || undefined,
          value: amount,
          currency: 'INR',
          items: [{ item_id: plan, item_name: 'LexAmplify ' + (plan || 'plan'), item_category: prd, price: amount, quantity: 1 }],
        },
      });
    } catch { /* noop */ }
    try { Api.trackVisit({ event: 'purchase', plan, period: prd, txnid, amount }); } catch { /* noop */ }
  }, [returnStatus]); // eslint-disable-line react-hooks/exhaustive-deps

  const clearReturn = () => { params.delete('status'); params.delete('reason'); setParams(params, { replace: true }); };

  const subscribe = async (planKey) => {
    setErr(''); setBusy(planKey);
    try {
      const res = await Api.checkout({ plan: planKey, period, autopay, state_code: stateCode });
      if (res.checkout_url && res.fields) {
        Api.submitToPayU(res.checkout_url, res.fields); // full-page redirect to PayU
        return;
      }
      setErr('Checkout could not be started.');
    } catch (e) { setErr(e.message); } finally { setBusy(''); }
  };

  const cancel = async () => {
    if (!window.confirm('Cancel auto-renewal? You keep access until your current period ends.')) return;
    setBusy('cancel'); setErr('');
    try { await Api.cancelSub(); await load(); } catch (e) { setErr(e.message); } finally { setBusy(''); }
  };

  if (!data) {
    return <div style={{ padding: 32 }}>{err ? <StatusBanner kind="error">{err}</StatusBanner> : <div className="lx-muted">Loading billing…</div>}</div>;
  }

  const plans = data.plans || [];
  const currentPlan = (status && status.plan) || (data.current && data.current.plan) || 'free';
  const sub = status && status.subscription;
  const paymentsOn = data.payments_enabled;

  return (
    <div style={{ maxWidth: 960, margin: '0 auto', padding: '28px 24px 64px' }}>
      <h1 className="lx-h1" style={{ fontSize: 28, marginBottom: 6 }}>Plans & billing</h1>
      <p className="lx-muted" style={{ marginBottom: 24 }}>Manage your LexAmplify subscription and UPI AutoPay.</p>

      {returnStatus === 'success' && <StatusBanner kind="success" onClose={clearReturn}>Payment successful — your plan is now active.</StatusBanner>}
      {returnStatus === 'failed' && <StatusBanner kind="error" onClose={clearReturn}>Payment did not complete{params.get('reason') ? ` (${params.get('reason')})` : ''}. No charge was made.</StatusBanner>}
      {err && <StatusBanner kind="error" onClose={() => setErr('')}>{err}</StatusBanner>}
      {!paymentsOn && <StatusBanner kind="info">Online payments are being finalised. Please check back shortly.</StatusBanner>}

      {/* current subscription */}
      <div className="lx-card lx-card--pad" style={{ marginBottom: 24 }}>
        <div className="lx-between" style={{ alignItems: 'flex-start', flexWrap: 'wrap', gap: 16 }}>
          <div>
            <div className="lx-eyebrow lx-muted" style={{ fontSize: 12, letterSpacing: '.08em', textTransform: 'uppercase' }}>Current plan</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--ink)', marginTop: 4 }}>
              {currentPlan.charAt(0).toUpperCase() + currentPlan.slice(1)}
              {status && status.plan_status && status.plan_status !== 'none' &&
                <span className={`lx-badge lx-badge--${status.plan_status === 'active' ? 'ok' : status.plan_status === 'canceled' || status.plan_status === 'expired' ? 'risk' : 'warn'}`} style={{ marginLeft: 10, verticalAlign: 'middle' }}>{status.plan_status}</span>}
            </div>
            {sub && sub.current_period_end &&
              <div className="lx-muted" style={{ marginTop: 6, fontSize: 13.5 }}>
                {sub.cancel_at_period_end ? 'Access until' : (sub.autopay ? 'Auto-renews on' : 'Renews on')} <b>{sub.current_period_end}</b>
                {sub.autopay && !sub.cancel_at_period_end && <span className="lx-badge lx-badge--ok" style={{ marginLeft: 8 }}>UPI AutoPay</span>}
              </div>}
          </div>
          {sub && sub.autopay && !sub.cancel_at_period_end && sub.status === 'active' &&
            <button className="lx-btn lx-btn--ghost" onClick={cancel} disabled={busy === 'cancel'}>
              {busy === 'cancel' ? 'Cancelling…' : 'Cancel auto-renewal'}</button>}
        </div>
      </div>

      {/* period toggle + autopay */}
      <div className="lx-between" style={{ marginBottom: 18, flexWrap: 'wrap', gap: 14 }}>
        <div style={{ display: 'inline-flex', border: '1px solid var(--rule)', borderRadius: 999, overflow: 'hidden' }}>
          {['monthly', 'annual'].map((p) => (
            <button key={p} onClick={() => setPeriod(p)}
              style={{ padding: '9px 20px', border: 0, cursor: 'pointer', fontSize: 14, fontWeight: 600,
                background: period === p ? 'var(--accent)' : 'transparent', color: period === p ? '#fff' : 'var(--ink-soft)' }}>
              {p === 'annual' ? 'Annual (save)' : 'Monthly'}</button>
          ))}
        </div>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 14, color: 'var(--ink-soft)', cursor: 'pointer' }}>
          <input type="checkbox" checked={autopay} onChange={(e) => setAutopay(e.target.checked)} />
          UPI AutoPay (auto-renew)
        </label>
      </div>

      {/* place of supply (GST) */}
      <div style={{ marginBottom: 20 }}>
        <label htmlFor="lx-gst-state" className="lx-muted" style={{ fontSize: 13, display: 'block', marginBottom: 6 }}>
          Billing state <span style={{ color: 'var(--ink-soft)' }}>(for your GST invoice)</span>
        </label>
        <select id="lx-gst-state" value={stateCode} onChange={(e) => setStateCode(e.target.value)}
          style={{ padding: '10px 12px', borderRadius: 10, border: '1px solid var(--rule)', fontSize: 14,
            minWidth: 280, maxWidth: '100%', background: 'var(--paper, #fff)', color: 'var(--ink)' }}>
          <option value="">Select your state…</option>
          {STATES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </div>

      {/* plan cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 18 }}>
        {plans.map((pl) => {
          const price = period === 'annual' ? pl.annual_inr : pl.monthly_inr;
          const isCurrent = pl.key === currentPlan;
          return (
            <div key={pl.key} className="lx-card lx-card--pad" style={{ display: 'flex', flexDirection: 'column', border: isCurrent ? '2px solid var(--accent)' : '1px solid var(--rule)' }}>
              <div style={{ fontSize: 18, fontWeight: 700, color: 'var(--ink)' }}>{pl.display}</div>
              <div className="lx-muted" style={{ fontSize: 13, marginTop: 2 }}>{pl.tagline}</div>
              <div style={{ margin: '14px 0 4px' }}>
                <span style={{ fontSize: 30, fontWeight: 800, color: 'var(--ink)' }}>{pl.key === 'free' ? 'Free' : inr(price)}</span>
                {pl.key !== 'free' && <span className="lx-muted" style={{ fontSize: 13 }}> /{period === 'annual' ? 'yr' : 'mo'}</span>}
              </div>
              <ul style={{ listStyle: 'none', padding: 0, margin: '12px 0 18px', flex: 1 }}>
                {(pl.features || []).map((f, i) => (
                  <li key={i} style={{ fontSize: 13.5, color: 'var(--ink-soft)', padding: '5px 0', display: 'flex', gap: 8 }}>
                    <span style={{ color: 'var(--accent)' }}>✓</span>{f}</li>
                ))}
              </ul>
              {pl.purchasable
                ? <button className={`lx-btn ${isCurrent ? 'lx-btn--ghost' : 'lx-btn--primary'}`} disabled={!paymentsOn || busy === pl.key}
                    onClick={() => subscribe(pl.key)}>
                    {busy === pl.key ? 'Starting…' : isCurrent ? 'Change / renew' : `Choose ${pl.display}`}</button>
                : <button className="lx-btn lx-btn--ghost" disabled>Included</button>}
            </div>
          );
        })}
      </div>

      <p className="lx-muted" style={{ fontSize: 12.5, marginTop: 24, textAlign: 'center' }}>
        Payments are processed securely by PayU. By subscribing with UPI AutoPay you authorise recurring debits per your mandate.
        See our <a href="#/refunds" style={{ color: 'var(--accent)' }}>Refund &amp; Cancellation</a> and <a href="#/terms" style={{ color: 'var(--accent)' }}>Terms</a>.
      </p>
    </div>
  );
}
