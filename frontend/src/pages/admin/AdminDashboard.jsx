import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getAnalytics } from '../../services/adminApi.js';
import { LineChart, BarRows } from './charts.jsx';

export default function AdminDashboard() {
  const [a, setA] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    let alive = true;
    getAnalytics().then((d) => alive && setA(d)).catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
  }, []);

  if (err) return <div className="adm-err">{err}</div>;
  if (!a) return <div className="adm-loading">Loading dashboard…</div>;

  const t = a.totals || {};
  return (
    <>
      <div className="adm-head">
        <h1>Admin dashboard</h1>
        <p>Platform at a glance — users, plans, and activity.</p>
      </div>

      <div className="adm-kpis">
        <div className="adm-kpi">
          <div className="adm-kpi__num">{t.users ?? 0}</div>
          <div className="adm-kpi__label">Total users</div>
          <div className="adm-kpi__sub">+{a.new_users?.last_7d ?? 0} this week</div>
        </div>
        <div className="adm-kpi">
          <div className="adm-kpi__num">{a.active_users?.last_30d ?? 0}</div>
          <div className="adm-kpi__label">Active (30d)</div>
          <div className="adm-kpi__sub">{a.active_users?.last_7d ?? 0} in last 7d</div>
        </div>
        <div className="adm-kpi">
          <div className="adm-kpi__num">{t.firms ?? 0}</div>
          <div className="adm-kpi__label">Firms / chambers</div>
          <div className="adm-kpi__sub">{t.cases ?? 0} matters</div>
        </div>
        <div className="adm-kpi">
          <div className="adm-kpi__num">{(t.blocked ?? 0) + (t.suspended ?? 0)}</div>
          <div className="adm-kpi__label">Blocked / suspended</div>
          <div className="adm-kpi__sub">{t.blocked ?? 0} blocked · {t.suspended ?? 0} held</div>
        </div>
      </div>

      <div className="adm-grid">
        <div className="adm-card">
          <div className="adm-card__t">New signups — last 30 days</div>
          <LineChart data={a.signups_30d || []} />
        </div>
        <div style={{ display: 'grid', gap: 16 }}>
          <div className="adm-card">
            <div className="adm-card__t">Plans</div>
            <BarRows data={a.plan_distribution || {}} order={['free', 'pro', 'firm']} />
          </div>
          <div className="adm-card">
            <div className="adm-card__t">Account status</div>
            <BarRows data={a.status_distribution || {}} order={['active', 'suspended', 'blocked']} />
          </div>
        </div>
      </div>

      <div style={{ marginTop: 18 }}>
        <Link to="/admin/users" className="adm-btn adm-btn--primary">Manage users →</Link>
      </div>
    </>
  );
}
