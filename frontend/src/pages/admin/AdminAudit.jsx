import { useEffect, useState } from 'react';
import { motion } from 'motion/react';
import {
  Search, Download, Pencil, Ban, CreditCard, LogIn, LogOut, ScrollText,
} from 'lucide-react';
import { getAudit } from '../../services/adminApi.js';
import { Page, EASE } from './ui.jsx';

const fmt = (s) => (s ? new Date(s).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—');

const ACTION = {
  admin_user_edit:         { label: 'Edited profile', Icon: Pencil, cls: 'default' },
  admin_user_status:       { label: 'Changed status', Icon: Ban, cls: 'warn' },
  admin_user_plan:         { label: 'Changed plan', Icon: CreditCard, cls: 'default' },
  admin_impersonate_start: { label: 'Logged in as user', Icon: LogIn, cls: 'danger' },
  admin_impersonate_stop:  { label: 'Stopped impersonation', Icon: LogIn, cls: 'default' },
  admin_revoke_sessions:   { label: 'Forced sign-out', Icon: LogOut, cls: 'warn' },
};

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
    <Page>
      <div className="adm-head">
        <h1>Audit log</h1>
        <p>Every admin action, newest first. {events.length} recorded.</p>
      </div>

      <div className="adm-toolbar">
        <div className="adm-search">
          <Search size={16} className="adm-search__ic" />
          <input placeholder="Filter by action, email or detail…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className="adm-btn" onClick={download} disabled={!events.length}><Download size={15} /> Export CSV</button>
      </div>

      {rows.length === 0 ? (
        <div className="adm-empty"><ScrollText size={28} style={{ opacity: 0.4, marginBottom: 8 }} /><div>No admin actions{needle ? ' match your filter' : ' recorded yet'}.</div></div>
      ) : (
        <ul className="adm-feed adm-feed--audit">
          {rows.map((e, i) => {
            const meta = ACTION[e.action] || { label: e.action, Icon: ScrollText, cls: 'default' };
            const { Icon } = meta;
            return (
              <motion.li key={e.id}
                initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }}
                transition={{ duration: 0.3, ease: EASE, delay: Math.min(i * 0.025, 0.4) }}>
                <span className={`adm-pill adm-pill--${meta.cls}`}><Icon size={12} /> {meta.label}</span>
                <span className="adm-feed__det">
                  <b>{e.actor_email || `admin #${e.actor_id}`}</b> · {e.detail}
                  {e.target_id ? <span className="adm-feed__tgt"> → {e.target_type || 'user'} #{e.target_id}</span> : null}
                </span>
                <span className="adm-feed__at">{fmt(e.at)}{e.ip ? ` · ${e.ip}` : ''}</span>
              </motion.li>
            );
          })}
        </ul>
      )}
    </Page>
  );
}
