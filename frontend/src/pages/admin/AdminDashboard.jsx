import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Users, Activity, Building2, ShieldAlert, ArrowRight } from 'lucide-react';
import { getAnalytics } from '../../services/adminApi.js';
import { LineChart, BarRows } from './charts.jsx';
import { Page, Reveal, Stagger, CountUp, SkeletonKpis } from './ui.jsx';

function Kpi({ Icon, tone, value, label, sub, suffix }) {
  return (
    <Reveal className="adm-kpi">
      <div className={`adm-kpi__ic adm-kpi__ic--${tone}`}><Icon size={18} strokeWidth={2.2} /></div>
      <div className="adm-kpi__num"><CountUp value={value} suffix={suffix || ''} /></div>
      <div className="adm-kpi__label">{label}</div>
      {sub && <div className="adm-kpi__sub">{sub}</div>}
    </Reveal>
  );
}

export default function AdminDashboard() {
  const [a, setA] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    let alive = true;
    getAnalytics().then((d) => alive && setA(d)).catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
  }, []);

  if (err) return <div className="adm-err">{err}</div>;
  if (!a) return (
    <div>
      <div className="adm-head"><h1>Admin dashboard</h1><p>Platform at a glance.</p></div>
      <SkeletonKpis n={4} />
    </div>
  );

  const t = a.totals || {};
  return (
    <Page>
      <div className="adm-head">
        <h1>Admin dashboard</h1>
        <p>Platform at a glance — users, plans, and activity.</p>
      </div>

      <Stagger className="adm-kpis">
        <Kpi Icon={Users} tone="accent" value={t.users ?? 0} label="Total users" sub={`+${a.new_users?.last_7d ?? 0} this week`} />
        <Kpi Icon={Activity} tone="ok" value={a.active_users?.last_30d ?? 0} label="Active (30d)" sub={`${a.active_users?.last_7d ?? 0} in last 7d`} />
        <Kpi Icon={Building2} tone="violet" value={t.firms ?? 0} label="Firms / chambers" sub={`${t.cases ?? 0} matters`} />
        <Kpi Icon={ShieldAlert} tone="risk" value={(t.blocked ?? 0) + (t.suspended ?? 0)} label="Blocked / suspended" sub={`${t.blocked ?? 0} blocked · ${t.suspended ?? 0} held`} />
      </Stagger>

      <Stagger className="adm-grid">
        <Reveal className="adm-card">
          <div className="adm-card__t">New signups — last 30 days</div>
          <LineChart data={a.signups_30d || []} />
        </Reveal>
        <Reveal style={{ display: 'grid', gap: 16 }}>
          <div className="adm-card">
            <div className="adm-card__t">Plans</div>
            <BarRows data={a.plan_distribution || {}} order={['free', 'pro', 'firm']} />
          </div>
          <div className="adm-card">
            <div className="adm-card__t">Account status</div>
            <BarRows data={a.status_distribution || {}} order={['active', 'suspended', 'blocked']} />
          </div>
        </Reveal>
      </Stagger>

      <Reveal style={{ marginTop: 18 }}>
        <Link to="/admin/users" className="adm-btn adm-btn--primary">Manage users <ArrowRight size={16} /></Link>
      </Reveal>
    </Page>
  );
}
