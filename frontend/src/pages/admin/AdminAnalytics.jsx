import { useEffect, useState } from 'react';
import { getAnalytics } from '../../services/adminApi.js';
import { LineChart, BarRows } from './charts.jsx';

export default function AdminAnalytics() {
  const [a, setA] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    let alive = true;
    getAnalytics().then((d) => alive && setA(d)).catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
  }, []);

  if (err) return <div className="adm-err">{err}</div>;
  if (!a) return <div className="adm-loading">Loading analytics…</div>;

  const t = a.totals || {};
  const nu = a.new_users || {};
  const au = a.active_users || {};
  return (
    <>
      <div className="adm-head">
        <h1>Analytics</h1>
        <p>Signups, activity, and the shape of the book of business.</p>
      </div>

      <div className="adm-kpis">
        <div className="adm-kpi"><div className="adm-kpi__num">{t.users ?? 0}</div><div className="adm-kpi__label">Total users</div></div>
        <div className="adm-kpi"><div className="adm-kpi__num">{nu.last_7d ?? 0}</div><div className="adm-kpi__label">New (7d)</div><div className="adm-kpi__sub">{nu.last_30d ?? 0} in 30d</div></div>
        <div className="adm-kpi"><div className="adm-kpi__num">{au.last_7d ?? 0}</div><div className="adm-kpi__label">Active (7d)</div><div className="adm-kpi__sub">{au.last_30d ?? 0} in 30d</div></div>
        <div className="adm-kpi"><div className="adm-kpi__num">{t.firms ?? 0}</div><div className="adm-kpi__label">Firms</div></div>
        <div className="adm-kpi"><div className="adm-kpi__num">{t.clients ?? 0}</div><div className="adm-kpi__label">Clients</div></div>
        <div className="adm-kpi"><div className="adm-kpi__num">{t.cases ?? 0}</div><div className="adm-kpi__label">Matters</div></div>
      </div>

      <div className="adm-card">
        <div className="adm-card__t">New signups — last 30 days</div>
        <LineChart data={a.signups_30d || []} height={160} />
      </div>

      <div className="adm-grid">
        <div className="adm-card">
          <div className="adm-card__t">Plan distribution</div>
          <BarRows data={a.plan_distribution || {}} order={['free', 'pro', 'firm']} />
        </div>
        <div className="adm-card">
          <div className="adm-card__t">Account status</div>
          <BarRows data={a.status_distribution || {}} order={['active', 'suspended', 'blocked']} />
        </div>
      </div>

      <p className="adm-muted" style={{ marginTop: 12 }}>
        Generated {a.generated_at ? new Date(a.generated_at).toLocaleString() : 'just now'}.
        Activity counts come from in-process metrics and reset on restart.
      </p>
    </>
  );
}
