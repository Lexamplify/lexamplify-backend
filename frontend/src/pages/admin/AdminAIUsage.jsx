import { useEffect, useState } from 'react';
import { Activity, Coins, Hash, Timer, Cpu, Users } from 'lucide-react';
import { getAiUsage } from '../../services/adminApi.js';
import { LineChart } from './charts.jsx';
import { Page, Reveal, Stagger, CountUp, SkeletonKpis } from './ui.jsx';

const DAY_OPTIONS = [7, 30, 90];

// Compact, locale-aware number for big token counts (e.g. 1.2M, 48.3k).
function compact(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}k`;
  return v.toLocaleString();
}
const usd = (n) => `$${(Number(n) || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const ms = (n) => `${(Number(n) || 0).toLocaleString()} ms`;

// KPI tile. Numeric metrics animate with CountUp; preformatted ones (cost,
// latency) render their display string directly so decimals aren't lost.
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

export default function AdminAIUsage() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setErr('');
    getAiUsage(days)
      .then((d) => { if (alive) { setData(d); setLoading(false); } })
      .catch((e) => { if (alive) { setErr(e.message); setLoading(false); } });
    return () => { alive = false; };
  }, [days]);

  const t = data?.totals || {};
  const byModel = data?.by_model || [];
  const topUsers = data?.top_users || [];
  // Backend returns days newest-first; chart reads left→right chronologically.
  const byDay = (data?.by_day || []).slice().reverse();
  const callSeries = byDay.map((r) => ({ date: r.day, count: r.calls }));
  const hasData = (t.calls || 0) > 0;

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
        <h1>AI usage</h1>
        <p>Model calls, token volume, and estimated cost from the AI gateway. Metadata only — no prompt or response content is stored.</p>
      </div>

      {Selector}

      {err && <div className="adm-err">{err}</div>}

      {loading && !data ? (
        <SkeletonKpis n={4} />
      ) : (
        <>
          <Stagger className="adm-kpis">
            <Kpi Icon={Activity} tone="accent" value={t.calls ?? 0} label="Total calls" sub={`over ${data?.days ?? days} days`} />
            <Kpi Icon={Hash} tone="violet" display={compact(t.total_tokens)} label="Tokens" sub={`${(t.total_tokens ?? 0).toLocaleString()} total`} />
            <Kpi Icon={Coins} tone="amber" display={usd(t.est_cost_usd)} label="Estimated cost" />
            <Kpi Icon={Timer} tone="ok" display={ms(t.avg_latency_ms)} label="Avg latency" />
          </Stagger>

          <Reveal className="adm-card">
            <div className="adm-card__t">Calls per day{loading ? <small>refreshing…</small> : null}</div>
            {callSeries.length > 1
              ? <LineChart data={callSeries} height={160} />
              : <div className="adm-muted" style={{ padding: 16 }}>Not enough days of activity to chart yet.</div>}
          </Reveal>

          <Reveal className="adm-card">
            <div className="adm-card__t">By model</div>
            {byModel.length === 0 ? (
              <div className="adm-muted" style={{ padding: 16 }}>No model activity in this window.</div>
            ) : (
              <table className="adm-table adm-table--tight">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th style={{ textAlign: 'right' }}>Calls</th>
                    <th style={{ textAlign: 'right' }}>Tokens</th>
                    <th style={{ textAlign: 'right' }}>Est. cost</th>
                  </tr>
                </thead>
                <tbody>
                  {byModel.map((r) => (
                    <tr key={r.model || 'unknown'} style={{ cursor: 'default' }}>
                      <td className="u-name"><Cpu size={13} style={{ verticalAlign: -2, marginRight: 6, opacity: 0.6 }} />{r.model || 'unknown'}</td>
                      <td style={{ textAlign: 'right' }}>{(r.calls ?? 0).toLocaleString()}</td>
                      <td style={{ textAlign: 'right' }}>{(r.total_tokens ?? 0).toLocaleString()}</td>
                      <td style={{ textAlign: 'right' }}>{usd(r.est_cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Reveal>

          <Reveal className="adm-card">
            <div className="adm-card__t">Top users <small>by estimated cost</small></div>
            {topUsers.length === 0 ? (
              <div className="adm-muted" style={{ padding: 16 }}>No attributed user activity in this window.</div>
            ) : (
              <table className="adm-table adm-table--tight">
                <thead>
                  <tr>
                    <th>User</th>
                    <th style={{ textAlign: 'right' }}>Calls</th>
                    <th style={{ textAlign: 'right' }}>Tokens</th>
                    <th style={{ textAlign: 'right' }}>Est. cost</th>
                  </tr>
                </thead>
                <tbody>
                  {topUsers.map((r) => (
                    <tr key={r.user_id} style={{ cursor: 'default' }}>
                      <td className="u-name"><Users size={13} style={{ verticalAlign: -2, marginRight: 6, opacity: 0.6 }} />#{r.user_id}</td>
                      <td style={{ textAlign: 'right' }}>{(r.calls ?? 0).toLocaleString()}</td>
                      <td style={{ textAlign: 'right' }}>{(r.total_tokens ?? 0).toLocaleString()}</td>
                      <td style={{ textAlign: 'right' }}>{usd(r.est_cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Reveal>

          {!hasData && !err && (
            <p className="adm-muted" style={{ marginTop: 12 }}>
              No AI calls recorded in the selected window. Metering is populated by the AI gateway as calls are made.
            </p>
          )}
        </>
      )}
    </Page>
  );
}
