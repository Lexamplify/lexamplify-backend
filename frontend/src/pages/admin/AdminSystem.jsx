import { useEffect, useState, useCallback } from 'react';
import { Clock, MemoryStick, Server, Zap } from 'lucide-react';
import { getSystemStatus } from '../../services/adminApi.js';
import { Page, Reveal, Stagger, CountUp, PulseDot } from './ui.jsx';

const OK_WORDS = ['ok', 'yes', 'redis', 'available'];
const dotFor = (v) => {
  const s = String(v).toLowerCase();
  if (s === 'down' || s === 'no' || s.startsWith('error')) return 'bad';
  if (OK_WORDS.some((w) => s.startsWith(w))) return 'ok';
  return 'warn';
};
const fmtUptime = (sec) => {
  if (!sec && sec !== 0) return '—';
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return [d && `${d}d`, h && `${h}h`, `${m}m`].filter(Boolean).join(' ');
};
const label = (k) => k.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

export default function AdminSystem() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState('');
  const [at, setAt] = useState(null);

  const load = useCallback(() => {
    getSystemStatus()
      .then((d) => { setS(d); setErr(''); setAt(new Date()); })
      .catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  if (err && !s) return <div className="adm-err">{err}</div>;
  if (!s) return <div className="adm-loading">Checking system…</div>;

  const checks = s.checks || {};
  const scale = s.scale || {};
  const metrics = s.metrics || {};
  const counts = metrics.counts || {};
  const latency = metrics.latency || {};
  const storage = s.storage || {};
  const totalEvents = Object.values(counts).reduce((a, b) => a + (Number(b) || 0), 0);

  return (
    <Page>
      <div className="adm-head">
        <h1>System health</h1>
        <p>
          <PulseDot tone={s.ok ? 'ok' : 'bad'} />
          {s.ok ? 'All systems operational' : 'Degraded — see failing checks'}
          {at ? ` · refreshed ${at.toLocaleTimeString()}` : ''} · auto-refresh 15s
        </p>
      </div>

      <Stagger className="adm-kpis">
        <Reveal className="adm-kpi"><div className="adm-kpi__ic adm-kpi__ic--accent"><Clock size={18} /></div><div className="adm-kpi__num">{fmtUptime(metrics.uptime_seconds)}</div><div className="adm-kpi__label">Uptime</div></Reveal>
        <Reveal className="adm-kpi"><div className="adm-kpi__ic adm-kpi__ic--violet"><MemoryStick size={18} /></div><div className="adm-kpi__num"><CountUp value={s.memory_mb ?? 0} /><small> MB</small></div><div className="adm-kpi__label">Memory (RSS)</div></Reveal>
        <Reveal className="adm-kpi"><div className="adm-kpi__ic adm-kpi__ic--ok"><Server size={18} /></div><div className="adm-kpi__num">{scale.web_concurrency ?? '—'}</div><div className="adm-kpi__label">Web workers</div></Reveal>
        <Reveal className="adm-kpi"><div className="adm-kpi__ic adm-kpi__ic--amber"><Zap size={18} /></div><div className="adm-kpi__num"><CountUp value={totalEvents} /></div><div className="adm-kpi__label">Events since boot</div></Reveal>
      </Stagger>

      <Stagger className="adm-grid">
        <Reveal className="adm-card">
          <div className="adm-card__t">Service checks</div>
          <ul className="adm-checks">
            {Object.entries(checks).map(([k, v]) => (
              <li key={k}>
                <span className={`adm-dot adm-dot--${dotFor(v)}`} />
                <span className="adm-checks__k">{label(k)}</span>
                <span className="adm-checks__v">{String(v)}</span>
              </li>
            ))}
          </ul>
        </Reveal>

        <Reveal className="adm-card">
          <div className="adm-card__t">Scale posture</div>
          <dl className="adm-kv">
            {Object.entries(scale).map(([k, v]) => (
              <div key={k}><dt>{label(k)}</dt><dd>{String(v)}</dd></div>
            ))}
          </dl>
        </Reveal>
      </Stagger>

      {Object.keys(counts).length > 0 && (
        <Reveal className="adm-card">
          <div className="adm-card__t">Request counters <small>(since boot)</small></div>
          <div className="adm-tags">
            {Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
              <span key={k} className="adm-tag"><b>{v}</b> {k}</span>
            ))}
          </div>
        </Reveal>
      )}

      {Object.keys(latency).length > 0 && (
        <Reveal className="adm-card">
          <div className="adm-card__t">Latency</div>
          <table className="adm-table adm-table--tight">
            <thead><tr><th>Operation</th><th>Calls</th><th>Avg</th><th>Slowest</th></tr></thead>
            <tbody>
              {Object.entries(latency).map(([k, v]) => (
                <tr key={k}>
                  <td>{k}</td><td>{v.count}</td>
                  <td>{v.average_seconds}s</td><td>{v.slowest_seconds}s</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Reveal>
      )}

      {Object.keys(storage).length > 0 && (
        <Reveal className="adm-card">
          <div className="adm-card__t">Document storage</div>
          <dl className="adm-kv">
            {Object.entries(storage).map(([k, v]) => (
              <div key={k}><dt>{label(k)}</dt><dd>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd></div>
            ))}
          </dl>
        </Reveal>
      )}

      <p className="adm-muted" style={{ marginTop: 12 }}>{s.note || 'Counters reset when the server restarts.'}</p>
    </Page>
  );
}
