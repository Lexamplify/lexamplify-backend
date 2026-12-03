import { useEffect, useState } from 'react';
import { Users, UserPlus, Activity, Building2, Contact, Scale } from 'lucide-react';
import { getAnalytics } from '../../services/adminApi.js';
import { LineChart, BarRows } from './charts.jsx';
import { Page, Reveal, Stagger, CountUp, SkeletonKpis } from './ui.jsx';

function Kpi({ Icon, tone, value, label, sub }) {
  return (
    <Reveal className="adm-kpi">
      <div className={`adm-kpi__ic adm-kpi__ic--${tone}`}><Icon size={18} strokeWidth={2.2} /></div>
      <div className="adm-kpi__num"><CountUp value={value} /></div>
      <div className="adm-kpi__label">{label}</div>
      {sub && <div className="adm-kpi__sub">{sub}</div>}
    </Reveal>
  );
}

export default function AdminAnalytics() {
  const [a, setA] = useState(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    let alive = true;
    getAnalytics().then((d) => alive && setA(d)).catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
  }, []);

  if (err) return <div className="adm-err">{err}</div>;
  if (!a) return (
    <div><div className="adm-head"><h1>Analytics</h1><p>Loading…</p></div><SkeletonKpis n={6} /></div>
  );

  const t = a.totals || {};
  const nu = a.new_users || {};
  const au = a.active_users || {};
  return (
    <Page>
      <div className="adm-head">
        <h1>Analytics</h1>
        <p>Signups, activity, and the shape of the book of business.</p>
      </div>

      <Stagger className="adm-kpis">
        <Kpi Icon={Users} tone="accent" value={t.users ?? 0} label="Total users" />
        <Kpi Icon={UserPlus} tone="ok" value={nu.last_7d ?? 0} label="New (7d)" sub={`${nu.last_30d ?? 0} in 30d`} />
        <Kpi Icon={Activity} tone="violet" value={au.last_7d ?? 0} label="Active (7d)" sub={`${au.last_30d ?? 0} in 30d`} />
        <Kpi Icon={Building2} tone="amber" value={t.firms ?? 0} label="Firms" />
        <Kpi Icon={Contact} tone="accent" value={t.clients ?? 0} label="Clients" />
        <Kpi Icon={Scale} tone="ok" value={t.cases ?? 0} label="Matters" />
      </Stagger>

      <Reveal className="adm-card">
        <div className="adm-card__t">New signups — last 30 days</div>
        <LineChart data={a.signups_30d || []} height={160} />
      </Reveal>

      <Stagger className="adm-grid">
        <Reveal className="adm-card">
          <div className="adm-card__t">Plan distribution</div>
          <BarRows data={a.plan_distribution || {}} order={['free', 'pro', 'firm']} />
        </Reveal>
        <Reveal className="adm-card">
          <div className="adm-card__t">Account status</div>
          <BarRows data={a.status_distribution || {}} order={['active', 'suspended', 'blocked']} />
        </Reveal>
      </Stagger>

      <p className="adm-muted" style={{ marginTop: 12 }}>
        Generated {a.generated_at ? new Date(a.generated_at).toLocaleString() : 'just now'}.
        Activity counts come from in-process metrics and reset on restart.
      </p>
    </Page>
  );
}
