import { useEffect, useState, useCallback } from 'react';
import { Gift, TrendingUp, Wallet, Users, Target, Activity, BadgeCheck } from 'lucide-react';
import {
  getReferralOverview, getReferralConfig, setReferralConfig,
  getReferralPayouts, setReferralPayout,
  listReferralsAdmin, markReferralPaid, clawbackReferral,
} from '../../services/adminApi.js';
import { Page, Reveal, Stagger, CountUp, SkeletonKpis } from './ui.jsx';

const DAY_OPTIONS = [30, 90, 365];
const inr = (n) => `₹${(Number(n) || 0).toLocaleString('en-IN')}`;
const PROGRAMS = {
  A: 'A · Give-a-Month (double-sided credit)',
  B: 'B · Advocates’ Circle (milestone ladder)',
  C: 'C · Partner Payout (25% revenue share)',
};

function Kpi({ Icon, tone, value, display, label, sub }) {
  return (
    <Reveal className="adm-kpi">
      <div className={`adm-kpi__ic adm-kpi__ic--${tone}`}><Icon size={18} strokeWidth={2.2} /></div>
      <div className="adm-kpi__num">{display != null ? display : <CountUp value={value} />}</div>
      <div className="adm-kpi__label">{label}</div>
      {sub && <div className="adm-kpi__sub">{sub}</div>}
    </Reveal>
  );
}

export default function AdminReferrals() {
  const [days, setDays] = useState(90);
  const [data, setData] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [payouts, setPayouts] = useState([]);
  const [refs, setRefs] = useState([]);
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState('');

  const loadAll = useCallback((d) => {
    setLoading(true); setErr('');
    Promise.all([
      getReferralOverview(d),
      getReferralConfig().catch(() => null),
      getReferralPayouts().catch(() => ({ payouts: [] })),
      listReferralsAdmin({ limit: 50 }).catch(() => ({ referrals: [] })),
    ])
      .then(([ov, c, p, l]) => {
        setData(ov);
        if (c) setCfg(c.config || c);
        setPayouts(p?.payouts || p?.items || []);
        setRefs(l?.referrals || []);
        setLoading(false);
      })
      .catch((e) => { setErr(e.message); setLoading(false); });
  }, []);

  useEffect(() => { loadAll(days); }, [days, loadAll]);

  const saveCfg = async () => {
    setSaving(true); setNote('');
    try {
      await setReferralConfig({
        program_mode: cfg?.program_mode,
        campaign_multiplier: Number(cfg?.campaign_multiplier) || 1,
        extra: { credit_month_value: Number(cfg?.credit_month_value) || 0 },
      });
      setNote('Saved.');
      loadAll(days);
    } catch (e) { setNote(e.message || 'Save failed'); }
    finally { setSaving(false); }
  };

  const decide = async (id, status) => {
    try { await setReferralPayout(id, status); setPayouts((p) => p.filter((r) => r.id !== id)); }
    catch (e) { setErr(e.message || 'Could not update payout'); }
  };

  const markPaid = async (row) => {
    const raw = window.prompt(`Record a paid subscription for referee #${row.referee_user_id} — amount (₹)?`, '0');
    if (raw == null) return;
    const amount = Number(raw) || 0;
    try { await markReferralPaid({ referee_user_id: row.referee_user_id, amount }); loadAll(days); }
    catch (e) { setErr(e.message || 'Could not mark paid'); }
  };

  const clawback = async (row) => {
    if (!window.confirm(`Void referral for referee #${row.referee_user_id} and claw back unpaid rewards?`)) return;
    try { await clawbackReferral({ referee_user_id: row.referee_user_id }); loadAll(days); }
    catch (e) { setErr(e.message || 'Could not clawback'); }
  };

  const STATUS_TONE = { signed_up: 'free', activated: 'free', paid: 'active', rewarded: 'pro', void: 'blocked' };

  const ec = data?.economics || {};
  const f = data?.funnel || {};
  const v = data?.virality || {};
  const integ = data?.integrity || {};
  const top = data?.top_referrers || [];

  const Selector = (
    <div className="adm-toolbar" style={{ justifyContent: 'flex-end' }}>
      <label className="adm-muted" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        Window
        <select className="adm-select" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {DAY_OPTIONS.map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </label>
    </div>
  );

  return (
    <Page>
      <div className="adm-head">
        <h1>Referrals</h1>
        <p>Program economics — what the referral engine earns versus what it costs. Rewards are a ledger; cash payouts are approved here.</p>
      </div>

      {Selector}
      {err && <div className="adm-err">{err}</div>}

      {loading && !data ? (
        <SkeletonKpis n={4} />
      ) : (
        <>
          <Stagger className="adm-kpis">
            <Kpi Icon={Wallet} tone="amber" display={inr(ec.total_spend)} label="Total spend" sub="credits valued + cash paid" />
            <Kpi Icon={TrendingUp} tone="accent" display={inr(ec.attributed_revenue)} label="Attributed revenue" />
            <Kpi Icon={Target} tone="ok" display={inr(ec.net_roi)} label="Net ROI" sub={`${(ec.roi_ratio ?? 0).toFixed(2)}× return`} />
            <Kpi Icon={Gift} tone="violet" display={inr(ec.referral_cac)} label="Referral CAC" sub="spend per paid referral" />
          </Stagger>

          <Reveal className="adm-card">
            <div className="adm-card__t">Program &amp; campaign</div>
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-end' }}>
              <label className="adm-muted" style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 320 }}>
                Active program
                <select
                  className="adm-select"
                  value={cfg?.program_mode || 'B'}
                  onChange={(e) => setCfg((c) => ({ ...(c || {}), program_mode: e.target.value }))}
                >
                  {Object.entries(PROGRAMS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              </label>
              <label className="adm-muted" style={{ display: 'flex', flexDirection: 'column', gap: 6, width: 160 }}>
                Campaign multiplier
                <input
                  className="adm-select" type="number" step="0.5" min="1"
                  value={cfg?.campaign_multiplier ?? 1}
                  onChange={(e) => setCfg((c) => ({ ...(c || {}), campaign_multiplier: e.target.value }))}
                />
              </label>
              <label className="adm-muted" style={{ display: 'flex', flexDirection: 'column', gap: 6, width: 200 }}>
                ₹ value of one free month
                <input
                  className="adm-select" type="number" step="100" min="0"
                  value={cfg?.credit_month_value ?? 0}
                  onChange={(e) => setCfg((c) => ({ ...(c || {}), credit_month_value: e.target.value }))}
                />
              </label>
              <button className="adm-btn" onClick={saveCfg} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
              {note && <span className="adm-muted">{note}</span>}
            </div>
            <p className="adm-muted" style={{ marginTop: 10, fontSize: 13 }}>
              The engine is dormant until <code>REFERRALS_ENABLED</code> is set on the server. Switching program here changes how new rewards are computed; already-unlocked rewards are not retroactively changed.
            </p>
          </Reveal>

          <div className="adm-grid-2">
            <Reveal className="adm-card">
              <div className="adm-card__t">Funnel</div>
              <table className="adm-table adm-table--tight">
                <tbody>
                  <tr><td>Invited</td><td style={{ textAlign: 'right' }}>{f.invited ?? 0}</td></tr>
                  <tr><td>Signed up</td><td style={{ textAlign: 'right' }}>{f.signed_up ?? 0}</td></tr>
                  <tr><td>Activated</td><td style={{ textAlign: 'right' }}>{f.activated ?? 0}</td></tr>
                  <tr><td>Subscribed</td><td style={{ textAlign: 'right' }}>{f.paid ?? 0}</td></tr>
                  <tr><td className="u-name">Signup → paid</td><td style={{ textAlign: 'right' }}>{(f.signup_to_paid_pct ?? 0).toFixed(1)}%</td></tr>
                </tbody>
              </table>
            </Reveal>

            <Reveal className="adm-card">
              <div className="adm-card__t">Virality &amp; integrity</div>
              <table className="adm-table adm-table--tight">
                <tbody>
                  <tr><td>Active referrers</td><td style={{ textAlign: 'right' }}>{v.active_referrers ?? 0}</td></tr>
                  <tr><td>Referrals per referrer</td><td style={{ textAlign: 'right' }}>{(v.referrals_per_referrer ?? 0).toFixed(2)}</td></tr>
                  <tr><td>k-factor</td><td style={{ textAlign: 'right' }}>{(v.k_factor ?? 0).toFixed(2)}</td></tr>
                  <tr><td>Credit cost</td><td style={{ textAlign: 'right' }}>{inr(ec.credit_cost)}</td></tr>
                  <tr><td>Cash liability (pending)</td><td style={{ textAlign: 'right' }}>{inr(ec.cash_pending_liability)}</td></tr>
                  <tr><td>Clawed back / void</td><td style={{ textAlign: 'right' }}>{(integ.clawed_back_rewards ?? 0)} / {(integ.void ?? 0)}</td></tr>
                </tbody>
              </table>
            </Reveal>
          </div>

          <Reveal className="adm-card">
            <div className="adm-card__t">Top referrers</div>
            {top.length === 0 ? (
              <div className="adm-muted" style={{ padding: 16 }}>No referral activity in this window.</div>
            ) : (
              <table className="adm-table adm-table--tight">
                <thead>
                  <tr>
                    <th>User</th>
                    <th style={{ textAlign: 'right' }}>Referrals</th>
                    <th style={{ textAlign: 'right' }}>Paid</th>
                    <th style={{ textAlign: 'right' }}>Revenue</th>
                  </tr>
                </thead>
                <tbody>
                  {top.map((r) => (
                    <tr key={r.user_id} style={{ cursor: 'default' }}>
                      <td className="u-name"><Users size={13} style={{ verticalAlign: -2, marginRight: 6, opacity: 0.6 }} />#{r.user_id}</td>
                      <td style={{ textAlign: 'right' }}>{r.referrals ?? 0}</td>
                      <td style={{ textAlign: 'right' }}>{r.paid ?? 0}</td>
                      <td style={{ textAlign: 'right' }}>{inr(r.revenue)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Reveal>

          <Reveal className="adm-card">
            <div className="adm-card__t">Referrals <small>latest 50 — mark a subscription paid to unlock rewards</small></div>
            {refs.length === 0 ? (
              <div className="adm-muted" style={{ padding: 16 }}>No referrals yet.</div>
            ) : (
              <table className="adm-table adm-table--tight">
                <thead>
                  <tr>
                    <th>Referee</th>
                    <th>Referrer</th>
                    <th>Status</th>
                    <th style={{ textAlign: 'right' }}>Amount</th>
                    <th style={{ textAlign: 'right' }}>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {refs.map((r) => {
                    const done = r.status === 'paid' || r.status === 'rewarded';
                    const voided = r.status === 'void';
                    return (
                      <tr key={r.id}>
                        <td className="u-name">{r.referee_email || `#${r.referee_user_id}`}</td>
                        <td className="adm-muted">#{r.referrer_user_id}</td>
                        <td><span className={`adm-pill adm-pill--${STATUS_TONE[r.status] || 'default'}`}>{r.status}</span></td>
                        <td style={{ textAlign: 'right' }}>{r.amount_paid ? inr(r.amount_paid) : '—'}</td>
                        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                          {!done && !voided && (
                            <button className="adm-btn adm-btn--sm" onClick={() => markPaid(r)}>Mark paid</button>
                          )}
                          {done && (
                            <button className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => clawback(r)}>Clawback</button>
                          )}
                          {voided && <span className="adm-muted">voided</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </Reveal>

          <Reveal className="adm-card">
            <div className="adm-card__t">Cash payouts <small>pending approval</small></div>
            {payouts.length === 0 ? (
              <div className="adm-muted" style={{ padding: 16 }}>No cash payouts awaiting approval. (Credit rewards apply automatically — no payout needed.)</div>
            ) : (
              <table className="adm-table adm-table--tight">
                <thead>
                  <tr>
                    <th>Beneficiary</th>
                    <th style={{ textAlign: 'right' }}>Amount</th>
                    <th>Since</th>
                    <th style={{ textAlign: 'right' }}>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {payouts.map((r) => (
                    <tr key={r.id}>
                      <td className="u-name"><BadgeCheck size={13} style={{ verticalAlign: -2, marginRight: 6, opacity: 0.6 }} />#{r.beneficiary_user_id}</td>
                      <td style={{ textAlign: 'right' }}>{inr(r.amount)} {r.currency || 'INR'}</td>
                      <td className="adm-muted">{(r.created_at || '').slice(0, 10)}</td>
                      <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                        <button className="adm-btn adm-btn--sm" onClick={() => decide(r.id, 'paid')}>Mark paid</button>
                        <button className="adm-btn adm-btn--sm adm-btn--ghost" style={{ marginLeft: 6 }} onClick={() => decide(r.id, 'void')}>Void</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Reveal>

          <Reveal className="adm-card" style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <Activity size={16} style={{ opacity: 0.6 }} />
            <span className="adm-muted">Rewards granted (credit-months): <strong>{ec.credit_months_granted ?? 0}</strong> · valued at {inr(ec.credit_month_value)}/month.</span>
          </Reveal>
        </>
      )}
    </Page>
  );
}
