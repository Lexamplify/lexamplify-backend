import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'motion/react';
import {
  ArrowLeft, CreditCard, Ban, LogIn, Pencil, LogOut, Download, X,
  ShieldCheck, Building2, Clock, CheckCircle2,
} from 'lucide-react';
import {
  getUser, editUser, setUserStatus, setUserPlan, impersonate, revokeSessions,
} from '../../services/adminApi.js';
import { Page, Reveal, Stagger, EASE } from './ui.jsx';

const PLANS = ['free', 'pro', 'firm'];
const PLAN_STATUSES = ['none', 'trialing', 'active', 'past_due', 'canceled'];

const fmtDateTime = (s) =>
  s ? new Date(s).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—';
const fmtDate = (s) =>
  s ? new Date(s).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—';

export default function AdminUserDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const [u, setU] = useState(null);
  const [err, setErr] = useState('');
  const [modal, setModal] = useState(null);
  const [note, setNote] = useState('');

  const load = useCallback(() => {
    getUser(id).then((d) => { setU(d.user); setErr(''); }).catch((e) => setErr(e.message));
  }, [id]);
  useEffect(() => { load(); }, [load]);

  const forceSignOut = async () => {
    if (!window.confirm(`Force ${u.name || u.email} to sign out of all devices? They can sign back in immediately.`)) return;
    try { await revokeSessions(u.id); setNote('Signed the user out of all devices.'); setTimeout(() => setNote(''), 4000); }
    catch (e) { setErr(e.message); }
  };
  const exportJson = () => {
    const blob = new Blob([JSON.stringify(u, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = `lexamplify-user-${u.id}.json`; a.click(); URL.revokeObjectURL(url);
  };

  if (err) return <div className="adm-err">{err}</div>;
  if (!u) return <div className="adm-loading">Loading user…</div>;

  const counts = u.counts || {};
  return (
    <Page>
      <div className="adm-detail__top">
        <button className="adm-back" onClick={() => nav('/admin/users')}><ArrowLeft size={15} /> All users</button>
      </div>

      <Reveal className="adm-detail__hd">
        <div>
          <h1>{u.name || 'Unnamed user'} {u.is_admin && <span className="adm-pill adm-pill--admin"><ShieldCheck size={11} /> admin</span>}</h1>
          <p>{u.email}{u.phone ? ` · ${u.phone}` : ''} · joined {fmtDate(u.created_at)}</p>
        </div>
        <div className="adm-detail__badges">
          <span className={`adm-pill adm-pill--${u.status}`}>{u.status}</span>
          <span className={`adm-pill adm-pill--${u.plan}`}>{u.plan}{u.plan_status !== 'none' ? ` · ${u.plan_status}` : ''}</span>
        </div>
      </Reveal>

      <Reveal className="adm-detail__actions">
        <button className="adm-btn adm-btn--primary" onClick={() => setModal('plan')}><CreditCard size={15} /> Change plan</button>
        <button className={`adm-btn ${u.status === 'active' ? 'adm-btn--warn' : ''}`} onClick={() => setModal('status')}>
          <Ban size={15} /> {u.status === 'active' ? 'Block / suspend' : 'Change status'}
        </button>
        <button className="adm-btn adm-btn--danger" disabled={u.is_admin || u.status !== 'active'} onClick={() => setModal('impersonate')}>
          <LogIn size={15} /> Log in as user
        </button>
        <button className="adm-btn" onClick={() => setModal('profile')}><Pencil size={15} /> Edit profile</button>
        <button className="adm-btn" onClick={forceSignOut}><LogOut size={15} /> Force sign-out</button>
        <button className="adm-btn" onClick={exportJson}><Download size={15} /> Export JSON</button>
      </Reveal>

      <AnimatePresence>
        {note && (
          <motion.div className="adm-ok" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            <CheckCircle2 size={15} /> {note}
          </motion.div>
        )}
      </AnimatePresence>

      <Stagger className="adm-detail__grid">
        <Reveal className="adm-card">
          <div className="adm-card__t">Account</div>
          <dl className="adm-kv">
            <div><dt>Status</dt><dd><span className={`adm-pill adm-pill--${u.status}`}>{u.status}</span>{u.status_reason ? <span className="adm-kv__note">{u.status_reason}</span> : null}</dd></div>
            <div><dt>Plan</dt><dd>{u.plan} / {u.plan_status}</dd></div>
            <div><dt>Trial ends</dt><dd>{fmtDate(u.trial_ends_at)}</dd></div>
            <div><dt>Role</dt><dd>{u.role || '—'}</dd></div>
            <div><dt>Phone verified</dt><dd>{u.phone_verified ? 'Yes' : 'No'}</dd></div>
            <div><dt>Last login</dt><dd>{fmtDateTime(u.last_login_at)}{u.last_login_ip ? ` · ${u.last_login_ip}` : ''}</dd></div>
          </dl>
        </Reveal>

        <Reveal className="adm-card">
          <div className="adm-card__t"><Building2 size={15} style={{ marginRight: 6, verticalAlign: '-2px' }} />Firms &amp; data</div>
          {u.firms?.length ? (
            <ul className="adm-firms">
              {u.firms.map((f) => (
                <li key={f.firm_id}>
                  <b>{f.name || `Firm #${f.firm_id}`}</b>
                  <span>{f.role}{f.is_owner ? ' · owner' : ''}</span>
                </li>
              ))}
            </ul>
          ) : <p className="adm-muted">No firm membership.</p>}
          <div className="adm-counts">
            <div className="adm-count"><b>{counts.clients ?? 0}</b><span>Clients</span></div>
            <div className="adm-count"><b>{counts.cases ?? 0}</b><span>Matters</span></div>
            <div className="adm-count"><b>{counts.hearings ?? 0}</b><span>Hearings</span></div>
            <div className="adm-count"><b>{counts.drafts ?? 0}</b><span>Drafts</span></div>
          </div>
        </Reveal>
      </Stagger>

      <Reveal className="adm-card">
        <div className="adm-card__t"><Clock size={15} style={{ marginRight: 6, verticalAlign: '-2px' }} />Recent activity</div>
        {u.recent_activity?.length ? (
          <ul className="adm-feed">
            {u.recent_activity.map((e) => (
              <li key={e.id}>
                <span className="adm-feed__act">{e.action}</span>
                <span className="adm-feed__det">{e.detail}</span>
                <span className="adm-feed__at">{fmtDateTime(e.at)}</span>
              </li>
            ))}
          </ul>
        ) : <p className="adm-muted">No recorded activity.</p>}
      </Reveal>

      <AnimatePresence>
        {modal === 'status' && <StatusModal u={u} onClose={() => setModal(null)} onDone={() => { setModal(null); load(); }} />}
        {modal === 'plan' && <PlanModal u={u} onClose={() => setModal(null)} onDone={() => { setModal(null); load(); }} />}
        {modal === 'profile' && <ProfileModal u={u} onClose={() => setModal(null)} onDone={() => { setModal(null); load(); }} />}
        {modal === 'impersonate' && <ImpersonateModal u={u} onClose={() => setModal(null)} />}
      </AnimatePresence>
    </Page>
  );
}

function Modal({ title, children, onClose }) {
  return (
    <motion.div className="adm-modal" onMouseDown={(e) => e.target === e.currentTarget && onClose()}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
      <motion.div className="adm-modal__box" role="dialog" aria-modal="true"
        initial={{ opacity: 0, scale: 0.94, y: 12 }} animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.96, y: 8 }} transition={{ type: 'spring', stiffness: 460, damping: 34 }}>
        <div className="adm-modal__hd"><h3>{title}</h3><button className="adm-modal__x" onClick={onClose}><X size={18} /></button></div>
        {children}
      </motion.div>
    </motion.div>
  );
}

function StatusModal({ u, onClose, onDone }) {
  const [status, setStatus] = useState(u.status === 'active' ? 'blocked' : 'active');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const save = async () => {
    setBusy(true); setErr('');
    try { await setUserStatus(u.id, { status, reason }); onDone(); }
    catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <Modal title="Change account status" onClose={onClose}>
      <div className="adm-field">
        <label>Status</label>
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="active">Active</option>
          <option value="suspended">Suspended (temporary hold)</option>
          <option value="blocked">Blocked (no access)</option>
        </select>
      </div>
      <div className="adm-field">
        <label>Reason <small>(shown in the audit log)</small></label>
        <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. payment dispute, abuse report…" />
      </div>
      {status !== 'active' && <p className="adm-modal__warn">This signs the user out of all devices immediately and prevents sign-in until reactivated.</p>}
      {err && <div className="adm-err">{err}</div>}
      <div className="adm-modal__ft">
        <button className="adm-btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button className={`adm-btn ${status === 'active' ? 'adm-btn--primary' : 'adm-btn--danger'}`} onClick={save} disabled={busy}>
          {busy ? 'Saving…' : status === 'active' ? 'Reactivate' : `Set ${status}`}
        </button>
      </div>
    </Modal>
  );
}

function PlanModal({ u, onClose, onDone }) {
  const [plan, setPlan] = useState(u.plan || 'free');
  const [planStatus, setPlanStatus] = useState(u.plan_status || 'none');
  const [trial, setTrial] = useState(u.trial_ends_at ? u.trial_ends_at.slice(0, 10) : '');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const save = async () => {
    setBusy(true); setErr('');
    try { await setUserPlan(u.id, { plan, plan_status: planStatus, trial_ends_at: trial || null, note }); onDone(); }
    catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <Modal title="Assign plan" onClose={onClose}>
      <div className="adm-field">
        <label>Plan</label>
        <select value={plan} onChange={(e) => setPlan(e.target.value)}>
          {PLANS.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
      </div>
      <div className="adm-field">
        <label>Billing status</label>
        <select value={planStatus} onChange={(e) => setPlanStatus(e.target.value)}>
          {PLAN_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </div>
      <div className="adm-field">
        <label>Trial ends <small>(optional)</small></label>
        <input type="date" value={trial} onChange={(e) => setTrial(e.target.value)} />
      </div>
      <div className="adm-field">
        <label>Note <small>(audit log)</small></label>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. comped for pilot" />
      </div>
      {err && <div className="adm-err">{err}</div>}
      <div className="adm-modal__ft">
        <button className="adm-btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="adm-btn adm-btn--primary" onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save plan'}</button>
      </div>
    </Modal>
  );
}

function ProfileModal({ u, onClose, onDone }) {
  const [name, setName] = useState(u.name || '');
  const [phone, setPhone] = useState(u.phone || '');
  const [role, setRole] = useState(u.role || '');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const save = async () => {
    setBusy(true); setErr('');
    try { await editUser(u.id, { name, phone, role }); onDone(); }
    catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <Modal title="Edit profile" onClose={onClose}>
      <div className="adm-field"><label>Name</label><input value={name} onChange={(e) => setName(e.target.value)} /></div>
      <div className="adm-field"><label>Phone</label><input value={phone} onChange={(e) => setPhone(e.target.value)} /></div>
      <div className="adm-field"><label>Role</label><input value={role} onChange={(e) => setRole(e.target.value)} /></div>
      {err && <div className="adm-err">{err}</div>}
      <div className="adm-modal__ft">
        <button className="adm-btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="adm-btn adm-btn--primary" onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
      </div>
    </Modal>
  );
}

function ImpersonateModal({ u, onClose }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const go = async () => {
    setBusy(true); setErr('');
    try {
      await impersonate(u.id);
      window.location.hash = '#/start';
      window.location.reload();
    } catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <Modal title="Log in as this user" onClose={onClose}>
      <p className="adm-modal__warn">
        You'll be signed in as <b>{u.name || u.email}</b> and see exactly what they see. A banner stays on screen
        the whole time, and one click returns you to your admin account. This is recorded in the audit log.
      </p>
      {err && <div className="adm-err">{err}</div>}
      <div className="adm-modal__ft">
        <button className="adm-btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="adm-btn adm-btn--danger" onClick={go} disabled={busy}>{busy ? 'Switching…' : 'Continue as user'}</button>
      </div>
    </Modal>
  );
}
