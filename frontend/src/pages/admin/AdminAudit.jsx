import { useEffect, useState } from 'react';
import { getAudit } from '../../services/adminApi.js';

const fmt = (s) => (s ? new Date(s).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—');

const ACTION_LABEL = {
  admin_user_edit: 'Edited profile',
  admin_user_status: 'Changed status',
  admin_user_plan: 'Changed plan',
  admin_impersonate_start: 'Logged in as user',
  admin_impersonate_stop: 'Stopped impersonation',
};
const actionClass = (a) =>
  a.includes('status') ? 'warn' : a.includes('impersonate') ? 'danger' : 'default';

function toCsv(events) {
  const head = ['when_utc', 'action', 'actor', 'detail', 'target', 'ip'];
  const esc = (v) => {
    const s = String(v ?? '');
    const safe = /^[=+\-@\t\r]/.test(s) ? `'${s}` : s;
    return `"${safe.replace(/"/g, '""')}"`;
  };
  const rows = events.map((e) => [e.at, e.action, e.actor_email || e.actor_id || '', e.detail, `${e.target_type || ''}:${e.target_id || ''}`, e.ip].map(esc).join(','));
  return [head.join(','), ...rows].join('\n');
}

export default function AdminAudit() {
  const [events, setEvents] = useState(null);
  const [err, setErr] = useState('');
  const [q, setQ] = useState('');

  useEffect(() => {
    let alive = true;
    getAudit(200).then((d) => alive && setEvents(d.events || [])).catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
  }, []);

  const download = () => {
    const blob = new Blob([toCsv(events || [])], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = `lexamplify-admin-audit-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click(); URL.revokeObjectURL(url);
  };

  if (err) return <div className="adm-err">{err}</div>;
  if (!events) return <div className="adm-loading">Loading audit log…</div>;

  const needle = q.trim().toLowerCase();
  const rows = needle
    ? events.filter((e) => [e.action, e.detail, e.actor_email, e.target_id].some((v) => String(v || '').toLowerCase().includes(needle)))
    : events;

  return (
    <>
      <div className="adm-head">
        <h1>Audit log</h1>
        <p>Every admin action, newest first. {events.length} recorded.</p>
      </div>

      <div className="adm-toolbar">
        <div className="adm-search">
          <input placeholder="Filter by action, email or detail…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className="adm-btn" onClick={download} disabled={!events.length}>Export CSV</button>
      </div>

      {rows.length === 0 ? (
        <div className="adm-empty">No admin actions{needle ? ' match your filter' : ' recorded yet'}.</div>
      ) : (
        <ul className="adm-feed adm-feed--audit">
          {rows.map((e) => (
            <li key={e.id}>
              <span className={`adm-pill adm-pill--${actionClass(e.action)}`}>{ACTION_LABEL[e.action] || e.action}</span>
              <span className="adm-feed__det">
                <b>{e.actor_email || `admin #${e.actor_id}`}</b> · {e.detail}
                {e.target_id ? <span className="adm-feed__tgt"> → {e.target_type || 'user'} #{e.target_id}</span> : null}
              </span>
              <span className="adm-feed__at">{fmt(e.at)}{e.ip ? ` · ${e.ip}` : ''}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
