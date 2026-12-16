import { useEffect, useState, useCallback, useMemo } from 'react';
import {
  IndianRupee, Users, Repeat, CalendarCheck, Wallet, RefreshCw,
  Search, ChevronRight, Zap, Tag, ArrowLeft,
} from 'lucide-react';
import * as Api from '../../services/subscriptionApi.js';
import { Page, Reveal, Stagger, CountUp, SkeletonKpis, SkeletonRows, PulseDot } from './ui.jsx';

const inr = (n) => '₹' + Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 });
const inr2 = (n) => '₹' + Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmtWhen = (s) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—');

const statusTone = (s) =>
  ['active', 'success', 'paid'].includes(s) ? 'active'
    : ['pending', 'past_due'].includes(s) ? 'suspended'
      : 'blocked';
const planTone = (p) => (p === 'firm' ? 'firm' : p === 'pro' ? 'pro' : 'free');

function Pill({ tone, children }) {
  return <span className={`adm-pill adm-pill--${tone}`}>{children}</span>;
}

// ── Simple modal ──────────────────────────────────────────────────────────────
function Modal({ title, children, onClose, onConfirm, confirmLabel = 'Confirm', busy, tone = 'primary', extra }) {
  return (
    <div className="adm-modal" onClick={onClose}>
      <div className="adm-modal__box" onClick={(e) => e.stopPropagation()}>
        <div className="adm-modal__hd"><h3>{title}</h3>
          <button className="adm-modal__x" onClick={onClose} aria-label="Close">×</button></div>
        {children}
        <div className="adm-modal__ft">
          {extra}
          <button className="adm-btn" onClick={onClose} disabled={busy}>Cancel</button>
          <button className={`adm-btn adm-btn--${tone}`} onClick={onConfirm} disabled={busy}>
            {busy ? 'Working…' : confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

// ── KPI strip ─────────────────────────────────────────────────────────────────
function Kpi({ Icon, tone, value, display, label }) {
  return (
    <Reveal className="adm-kpi">
      <div className={`adm-kpi__ic adm-kpi__ic--${tone}`}><Icon size={18} strokeWidth={2.2} /></div>
      <div className="adm-kpi__num">{display != null ? display : <CountUp value={value} />}</div>
      <div className="adm-kpi__label">{label}</div>
    </Reveal>
  );
}

export default function AdminBilling() {
  const [metrics, setMetrics] = useState(null);
  const [users, setUsers] = useState(null);
  const [sel, setSel] = useState(null);        // selected user_id (detail view)
  const [q, setQ] = useState('');
  const [err, setErr] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState('');
  const [modal, setModal] = useState(null);    // {type, ...}

  const load = useCallback(async () => {
    setErr('');
    try {
      const [m, u] = await Promise.all([Api.adminMetrics(), Api.adminBillingUsers()]);
      setMetrics(m);
      setUsers(u.users || []);
    } catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const selected = useMemo(
    () => (sel == null ? null : (users || []).find((u) => u.user_id === sel) || null),
    [sel, users]);

  const filtered = useMemo(() => {
    const t = q.trim().toLowerCase();
    if (!t) return users || [];
    return (users || []).filter((u) =>
      (u.email || '').toLowerCase().includes(t) || (u.name || '').toLowerCase().includes(t));
  }, [q, users]);

  const runRenewals = async () => {
    setBusy('renew'); setNote(''); setErr('');
    try { const r = await Api.adminRunRenewals(); setNote('Renewal engine ran: ' + JSON.stringify(r.summary || {})); await load(); }
    catch (e) { setErr(e.message); } finally { setBusy(''); }
  };

  // ── actions ──
  const chargeNow = async (sub, amount) => {
    setBusy('charge'); setNote(''); setErr('');
    try {
      const r = await Api.adminChargeNow(sub.id, { amount });
      setNote(`Charge sub #${sub.id}: ${r.charged ? '✓ charged' : '✗ not charged'} · ${inr2(r.amount_inr)} · PayU: ${JSON.stringify(r.payu_response)}`);
      setModal(null); await load();
    } catch (e) { setErr(e.message); } finally { setBusy(''); }
  };
  const savePrice = async (uid, monthly, annual, noteTxt) => {
    setBusy('price'); setNote(''); setErr('');
    try {
      await Api.adminSetPrice(uid, { monthly, annual, note: noteTxt });
      setNote('Custom price updated.'); setModal(null); await load();
    } catch (e) { setErr(e.message); } finally { setBusy(''); }
  };
  const doExtend = async (id) => {
    const days = window.prompt('Extend by how many days (goodwill/comp)?', '30');
    if (!days) return;
    setBusy('e' + id);
    try { await Api.adminExtendSub(id, parseInt(days, 10)); await load(); } catch (e) { setErr(e.message); } finally { setBusy(''); }
  };
  const doCancel = async (id) => {
    if (!window.confirm(`Cancel auto-renewal for subscription #${id}?`)) return;
    setBusy('c' + id);
    try { await Api.adminCancelSub(id); await load(); } catch (e) { setErr(e.message); } finally { setBusy(''); }
  };

  // ────────────────────────────────────────────────────────────────────────────
  return (
    <Page>
      <div className="adm-head" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', flexWrap: 'wrap', gap: 14 }}>
        <div>
          <h1><PulseDot tone="ok" /> Subscriptions &amp; revenue</h1>
          <p>Your own subscription billing — PayU UPI AutoPay, grouped by customer.</p>
        </div>
        <button className="adm-btn" onClick={runRenewals} disabled={busy === 'renew'}>
          <RefreshCw size={15} />{busy === 'renew' ? 'Running…' : 'Run renewals now'}
        </button>
      </div>

      {err && <div className="adm-err">{err}</div>}
      {note && <div className="adm-ok" style={{ wordBreak: 'break-word' }}>{note}</div>}

      {/* ── KPIs ── */}
      {!metrics ? <SkeletonKpis n={5} /> : (
        <Stagger className="adm-kpis" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(188px, 1fr))' }}>
          <Kpi Icon={IndianRupee} tone="ok" display={inr(metrics.mrr_inr)} label="MRR (est.)" />
          <Kpi Icon={Users} tone="accent" value={metrics.active_subscriptions} label="Active subscriptions" />
          <Kpi Icon={Repeat} tone="violet" value={metrics.active_mandates} label="Active mandates" />
          <Kpi Icon={CalendarCheck} tone="ok" display={inr(metrics.collected_this_month_inr)} label="Collected this month" />
          <Kpi Icon={Wallet} tone="amber" display={inr(metrics.total_collected_inr)} label="Total collected" />
        </Stagger>
      )}

      {selected ? (
        <CustomerDetail
          u={selected}
          onBack={() => { setSel(null); setNote(''); }}
          onCharge={(sub) => setModal({ type: 'charge', sub })}
          onPrice={() => setModal({ type: 'price', u: selected })}
          onExtend={doExtend} onCancel={doCancel} busy={busy}
        />
      ) : (
        <>
          <div className="adm-toolbar" style={{ marginTop: 20 }}>
            <div className="adm-search">
              <Search size={16} className="adm-search__ic" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search customers by email or name…" />
            </div>
            <span className="adm-muted">{filtered.length} customer{filtered.length === 1 ? '' : 's'}</span>
          </div>

          {!users ? <SkeletonRows n={6} cols={6} /> : (
            <Reveal>
              <table className="adm-table">
                <thead><tr>
                  <th>Customer</th><th>Plan</th><th>Status</th><th>Subs</th>
                  <th>Mandate</th><th style={{ textAlign: 'right' }}>Collected</th><th></th>
                </tr></thead>
                <tbody>
                  {filtered.map((u) => (
                    <tr key={u.user_id} onClick={() => { setSel(u.user_id); setNote(''); setErr(''); }}>
                      <td>
                        <div className="u-name">{u.name || '—'}</div>
                        <div className="u-email">{u.email || `user #${u.user_id}`}</div>
                      </td>
                      <td><Pill tone={planTone(u.plan)}>{u.plan}</Pill>
                        {u.price_override && <Tag size={13} style={{ marginLeft: 6, verticalAlign: '-2px', color: 'var(--accent)' }} />}</td>
                      <td><Pill tone={statusTone(u.plan_status)}>{u.plan_status}</Pill></td>
                      <td>{u.subscription_count}</td>
                      <td>{u.active_mandates > 0
                        ? <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}><span className="adm-dot adm-dot--ok" />{u.active_mandates}</span>
                        : <span className="adm-muted">—</span>}</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{inr2(u.total_collected)}</td>
                      <td style={{ textAlign: 'right', color: 'var(--muted)' }}><ChevronRight size={16} /></td>
                    </tr>
                  ))}
                  {filtered.length === 0 && <tr><td colSpan={7}><div className="adm-empty">No customers found.</div></td></tr>}
                </tbody>
              </table>
            </Reveal>
          )}
        </>
      )}

      {/* ── modals ── */}
      {modal?.type === 'charge' && (
        <ChargeModal sub={modal.sub} busy={busy === 'charge'}
          onClose={() => setModal(null)} onConfirm={(amt) => chargeNow(modal.sub, amt)} />
      )}
      {modal?.type === 'price' && (
        <PriceModal u={modal.u} busy={busy === 'price'}
          onClose={() => setModal(null)} onSave={(m, a, n) => savePrice(modal.u.user_id, m, a, n)} />
      )}
    </Page>
  );
}

// ── Customer detail "page" ────────────────────────────────────────────────────
function CustomerDetail({ u, onBack, onCharge, onPrice, onExtend, onCancel, busy }) {
  const ov = u.price_override;
  return (
    <div style={{ marginTop: 22 }}>
      <div className="adm-detail__top">
        <button className="adm-back" onClick={onBack}><ArrowLeft size={14} style={{ verticalAlign: '-2px', marginRight: 4 }} />All customers</button>
      </div>
      <div className="adm-detail__hd">
        <div>
          <h1>{u.name || u.email || `User #${u.user_id}`}</h1>
          <p>{u.email}</p>
        </div>
        <div className="adm-detail__badges">
          <Pill tone={planTone(u.plan)}>{u.plan}</Pill>
          <Pill tone={statusTone(u.plan_status)}>{u.plan_status}</Pill>
          {ov && <span className="adm-pill adm-pill--admin"><Tag size={12} /> custom price</span>}
        </div>
      </div>

      <div className="adm-detail__actions">
        <button className="adm-btn adm-btn--primary" onClick={onPrice}><Tag size={15} />Set custom price</button>
      </div>

      <div className="adm-counts" style={{ marginBottom: 18 }}>
        <div className="adm-count"><b>{inr(u.total_collected)}</b><span>Collected</span></div>
        <div className="adm-count"><b>{u.subscription_count}</b><span>Subscriptions</span></div>
        <div className="adm-count"><b>{u.active_mandates}</b><span>Active mandates</span></div>
        <div className="adm-count"><b style={{ fontSize: 14 }}>{fmtWhen(u.last_txn_at)}</b><span>Last payment</span></div>
      </div>

      {ov && (
        <div className="adm-card" style={{ borderColor: 'var(--accent)' }}>
          <div className="adm-card__t"><Tag size={15} style={{ marginRight: 7 }} />Custom price <small>applied at checkout</small></div>
          <dl className="adm-kv">
            <div><dt>Monthly</dt><dd>{ov.monthly_inr != null ? inr2(ov.monthly_inr) : <span className="adm-muted">plan default</span>}</dd></div>
            <div><dt>Annual</dt><dd>{ov.annual_inr != null ? inr2(ov.annual_inr) : <span className="adm-muted">plan default</span>}</dd></div>
            {ov.note && <div><dt>Note</dt><dd style={{ fontWeight: 400 }}>{ov.note}</dd></div>}
          </dl>
        </div>
      )}

      {/* subscriptions */}
      <div className="adm-card">
        <div className="adm-card__t">Subscriptions <small>{u.subscriptions.length}</small></div>
        {u.subscriptions.length === 0 ? <div className="adm-muted">No subscriptions.</div> : (
          <table className="adm-table adm-table--tight">
            <thead><tr>
              <th>#</th><th>Plan</th><th>Period</th><th>Amount</th><th>Autopay</th>
              <th>Status</th><th>Renews</th><th></th>
            </tr></thead>
            <tbody>
              {u.subscriptions.map((s) => (
                <tr key={s.id} style={{ cursor: 'default' }}>
                  <td>{s.id}</td>
                  <td><Pill tone={planTone(s.plan)}>{s.plan}</Pill></td>
                  <td>{s.period}</td>
                  <td style={{ fontWeight: 600 }}>{inr2(s.amount_inr)}</td>
                  <td>{s.autopay
                    ? (s.cancel_at_period_end ? <span className="adm-muted">cancelling</span>
                      : <span style={{ color: 'var(--ok)', fontWeight: 600 }}>on</span>)
                    : <span className="adm-muted">off</span>}
                    {s.mandate_status && <span className="adm-muted" style={{ fontSize: 11, marginLeft: 6 }}>({s.mandate_status})</span>}</td>
                  <td><Pill tone={statusTone(s.status)}>{s.status}</Pill></td>
                  <td className="adm-muted">{s.current_period_end || '—'}</td>
                  <td style={{ whiteSpace: 'nowrap', textAlign: 'right' }}>
                    {s.autopay && s.mandate_status === 'active' &&
                      <button className="adm-btn adm-btn--sm adm-btn--primary" style={{ marginRight: 6 }}
                        title="Fire a recurring debit now" onClick={() => onCharge(s)}>
                        <Zap size={13} />Charge</button>}
                    <button className="adm-btn adm-btn--sm" onClick={() => onExtend(s.id)} disabled={busy === 'e' + s.id}>Extend</button>
                    {s.status === 'active' && !s.cancel_at_period_end &&
                      <button className="adm-btn adm-btn--sm" style={{ marginLeft: 6 }} onClick={() => onCancel(s.id)} disabled={busy === 'c' + s.id}>Cancel</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* transaction history */}
      <div className="adm-card">
        <div className="adm-card__t">Transaction history <small>{u.transactions.length}</small></div>
        {u.transactions.length === 0 ? <div className="adm-muted">No transactions.</div> : (
          <table className="adm-table adm-table--tight">
            <thead><tr>
              <th>Txn</th><th>Kind</th><th style={{ textAlign: 'right' }}>Amount</th><th>Status</th><th>When (IST)</th>
            </tr></thead>
            <tbody>
              {u.transactions.map((t, i) => (
                <tr key={i} style={{ cursor: 'default' }}>
                  <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{t.txnid}</td>
                  <td style={{ textTransform: 'capitalize' }}>{t.kind}</td>
                  <td style={{ textAlign: 'right', fontWeight: 600 }}>{inr2(t.amount_inr)}</td>
                  <td><Pill tone={statusTone(t.status)}>{t.status}</Pill></td>
                  <td className="adm-muted">{fmtWhen(t.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

// ── Charge-now modal ──────────────────────────────────────────────────────────
function ChargeModal({ sub, onClose, onConfirm, busy }) {
  const [amt, setAmt] = useState(String(sub.amount_inr || 1));
  return (
    <Modal title={`Charge subscription #${sub.id}`} onClose={onClose} busy={busy}
      tone="primary" confirmLabel="Charge now"
      onConfirm={() => { const v = parseFloat(amt); if (v > 0) onConfirm(v); }}>
      <div className="adm-modal__warn">
        This fires a <b>real recurring debit</b> on the registered UPI AutoPay mandate — actual money.
        PayU enforces the mandate cap and the ~24h pre-debit notice window.
      </div>
      <div className="adm-field">
        <label>Amount (₹)</label>
        <input type="number" min="1" step="1" value={amt} onChange={(e) => setAmt(e.target.value)} autoFocus />
      </div>
    </Modal>
  );
}

// ── Custom-price modal ────────────────────────────────────────────────────────
function PriceModal({ u, onClose, onSave, busy }) {
  const ov = u.price_override || {};
  const [monthly, setMonthly] = useState(ov.monthly_inr != null ? String(ov.monthly_inr) : '');
  const [annual, setAnnual] = useState(ov.annual_inr != null ? String(ov.annual_inr) : '');
  const [note, setNote] = useState(ov.note || '');
  return (
    <Modal title={`Custom price — ${u.email || 'user #' + u.user_id}`} onClose={onClose} busy={busy}
      tone="primary" confirmLabel="Save price"
      onConfirm={() => onSave(monthly, annual, note)}
      extra={(ov.monthly_inr != null || ov.annual_inr != null)
        ? <button className="adm-btn adm-btn--danger adm-btn--sm" disabled={busy}
            onClick={() => onSave('', '', '')} style={{ marginRight: 'auto' }}>Clear override</button>
        : null}>
      <p className="adm-muted" style={{ marginTop: 0, marginBottom: 14, fontSize: 13 }}>
        Leave a field blank to use the plan's standard price for that period. Applied at the customer's next checkout.
      </p>
      <div className="adm-field">
        <label>Monthly price (₹) <small>blank = plan default</small></label>
        <input type="number" min="1" step="1" value={monthly} onChange={(e) => setMonthly(e.target.value)} placeholder="plan default" autoFocus />
      </div>
      <div className="adm-field">
        <label>Annual price (₹) <small>blank = plan default</small></label>
        <input type="number" min="1" step="1" value={annual} onChange={(e) => setAnnual(e.target.value)} placeholder="plan default" />
      </div>
      <div className="adm-field">
        <label>Note <small>internal</small></label>
        <input type="text" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. enterprise deal, 20% discount" />
      </div>
    </Modal>
  );
}
