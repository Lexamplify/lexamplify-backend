import { useEffect, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion } from 'motion/react';
import { Search, ChevronLeft, ChevronRight, ShieldCheck } from 'lucide-react';
import { listUsers } from '../../services/adminApi.js';
import { Page, SkeletonRows, EASE } from './ui.jsx';

const fmtDate = (s) => (s ? new Date(s).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—');

export default function AdminUsers() {
  const nav = useNavigate();
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [plan, setPlan] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    listUsers({ q, status, plan, page, per_page: 25 })
      .then((d) => { setData(d); setErr(''); })
      .catch((e) => setErr(e.message))
      .finally(() => setLoading(false));
  }, [q, status, plan, page]);

  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => { setPage(1); }, [q, status, plan]);

  return (
    <Page>
      <div className="adm-head">
        <h1>Users</h1>
        <p>{data ? `${data.total} account${data.total === 1 ? '' : 's'}` : 'Loading…'}</p>
      </div>

      <div className="adm-toolbar">
        <div className="adm-search">
          <Search size={16} className="adm-search__ic" />
          <input placeholder="Search name, email or phone…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <select className="adm-select" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="suspended">Suspended</option>
          <option value="blocked">Blocked</option>
        </select>
        <select className="adm-select" value={plan} onChange={(e) => setPlan(e.target.value)}>
          <option value="">All plans</option>
          <option value="free">Free</option>
          <option value="pro">Pro</option>
          <option value="firm">Firm</option>
        </select>
      </div>

      {err && <div className="adm-err">{err}</div>}

      {loading && !data ? (
        <SkeletonRows n={8} cols={6} />
      ) : (
        <table className="adm-table">
          <thead>
            <tr>
              <th>User</th><th>Status</th><th>Plan</th><th>Firm</th><th>Joined</th><th>Last login</th>
            </tr>
          </thead>
          <tbody>
            {data?.users?.map((u, i) => (
              <motion.tr
                key={u.id}
                onClick={() => nav(`/admin/users/${u.id}`)}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.3, ease: EASE, delay: Math.min(i * 0.03, 0.4) }}
              >
                <td>
                  <div className="u-name">{u.name} {u.is_admin && <span className="adm-pill adm-pill--admin"><ShieldCheck size={11} /> admin</span>}</div>
                  <div className="u-email">{u.email}</div>
                </td>
                <td><span className={`adm-pill adm-pill--${u.status}`}>{u.status}</span></td>
                <td><span className={`adm-pill adm-pill--${u.plan}`}>{u.plan}</span>{u.plan_status !== 'none' && <small style={{ color: 'var(--muted)', marginLeft: 6 }}>{u.plan_status}</small>}</td>
                <td style={{ color: 'var(--muted)' }}>{u.firm_name || '—'}</td>
                <td style={{ color: 'var(--muted)' }}>{fmtDate(u.created_at)}</td>
                <td style={{ color: 'var(--muted)' }}>{fmtDate(u.last_login_at)}</td>
              </motion.tr>
            ))}
            {!loading && data?.users?.length === 0 && (
              <tr><td colSpan={6}><div className="adm-empty">No users match your filters.</div></td></tr>
            )}
          </tbody>
        </table>
      )}

      {data && data.pages > 1 && (
        <div className="adm-pager">
          <button className="adm-btn adm-btn--sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}><ChevronLeft size={15} /> Prev</button>
          <span>Page {data.page} of {data.pages}</span>
          <button className="adm-btn adm-btn--sm" disabled={page >= data.pages} onClick={() => setPage((p) => p + 1)}>Next <ChevronRight size={15} /></button>
        </div>
      )}
    </Page>
  );
}
