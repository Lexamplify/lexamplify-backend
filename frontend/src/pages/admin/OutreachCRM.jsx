import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';

/**
 * frontend/src/pages/admin/OutreachCRM.jsx
 *
 * Founder-only command center for the outreach sequence. People (leads) belong
 * to organizations/teams; roles are dynamic; the leads table filters and sorts
 * on every dimension and can be viewed flat or grouped by org.
 *
 *   • Campaign control bar — master Start/Pause + two-level gate read-out
 *     (server MARKETING_DRIP_ENABLED vs in-app campaign_active), daily cap,
 *     UTC send window.
 *   • Filter bar — multi-select chips (segment / tier / stage / role /
 *     drip_status), org picker + firm search, verified + engagement toggles,
 *     free-text search; sortable column headers; flat vs grouped-by-org view.
 *   • Per-lead + bulk controls — Pause/Resume/Stop, Send-next, stage, notes,
 *     org/role assignment.
 *   • Manage roles — add / remove the labels the role picker offers.
 *
 * Backend (all @admin_required):
 *   GET   /api/admin/marketing/stats
 *   GET   /api/admin/marketing/settings       PATCH (campaign_active/cap/window)
 *   GET   /api/admin/marketing/leads?...filters/sort/q...
 *   GET   /api/admin/marketing/leads/:id
 *   POST  /api/admin/marketing/leads          (import — now also role/tier/org/no-email)
 *   PATCH /api/admin/marketing/leads/:id       (stage/notes/replied/drip_status/org/role/tier/email)
 *   POST  /api/admin/marketing/leads/bulk
 *   POST  /api/admin/marketing/leads/:id/send-next
 *   GET   /api/admin/marketing/roles           POST / DELETE :id
 *   GET   /api/admin/marketing/orgs            POST / PATCH :id
 *   POST  /api/admin/marketing/migrate
 *
 * Design: light background only, single green accent (#34b233), no gradients.
 */

const ACCENT = '#34b233';
const API = import.meta.env.VITE_API_BASE_URL || '';

const STAGES = ['new', 'contacted', 'opened', 'engaged', 'replied', 'booked', 'unsubscribed', 'bounced'];
const SEGMENTS = ['solo', 'firm', 'corporate'];
const DRIP_STATUSES = ['active', 'paused', 'stopped'];

const STAGE_STYLE = {
  new:          { bg: '#eef1f4', fg: '#5c6366', dot: '#9aa0a6' },
  contacted:    { bg: '#eaf0f6', fg: '#3b6ea5', dot: '#3b6ea5' },
  opened:       { bg: '#fff6e6', fg: '#b4791b', dot: '#e0a32e' },
  engaged:      { bg: '#eafaef', fg: '#1f8a3b', dot: ACCENT },
  replied:      { bg: '#eafaef', fg: '#14702f', dot: ACCENT },
  booked:       { bg: '#e4f7ea', fg: '#0f5d27', dot: '#0f5d27' },
  unsubscribed: { bg: '#f1f1f2', fg: '#8a8f94', dot: '#b0b4b8' },
  bounced:      { bg: '#fdecec', fg: '#b5302b', dot: '#d64541' },
};
const DRIP_STYLE = {
  active:  { bg: '#eafaef', fg: '#1f8a3b', label: 'Active' },
  paused:  { bg: '#fff6e6', fg: '#b4791b', label: 'Paused' },
  stopped: { bg: '#fdecec', fg: '#b5302b', label: 'Stopped' },
};

function StageBadge({ stage }) {
  const s = STAGE_STYLE[stage] || STAGE_STYLE.new;
  return (
    <span className="oc-badge" style={{ background: s.bg, color: s.fg }}>
      <span className="oc-dot" style={{ background: s.dot }} />{stage}
    </span>
  );
}
function DripBadge({ status }) {
  const s = DRIP_STYLE[status] || DRIP_STYLE.active;
  return <span className="oc-badge" style={{ background: s.bg, color: s.fg }}>{s.label}</span>;
}

function fmtDate(v) {
  if (!v) return '—';
  const d = new Date((v || '').replace(' ', 'T') + (String(v).endsWith('Z') ? '' : 'Z'));
  if (isNaN(d.getTime())) return v;
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

async function apiGet(path) {
  const res = await fetch(`${API}${path}`, { credentials: 'include' });
  if (res.status === 403) { const e = new Error('restricted'); e.restricted = true; throw e; }
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).message || `Request failed (${res.status})`);
  return res.json();
}
async function apiSend(path, method, body) {
  const res = await fetch(`${API}${path}`, {
    method, credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  if (res.status === 403) { const e = new Error('restricted'); e.restricted = true; throw e; }
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).message || `Request failed (${res.status})`);
  return res.json();
}

function StatCard({ label, value, sub }) {
  return (
    <div className="oc-stat">
      <div className="oc-stat-val">{value}</div>
      <div className="oc-stat-label">{label}</div>
      {sub != null && <div className="oc-stat-sub">{sub}</div>}
    </div>
  );
}

const hourLabel = (h) => (h == null ? '—' : `${String(h).padStart(2, '0')}:00`);

function ChipRow({ label, options, selected, onToggle }) {
  if (!options.length) return null;
  return (
    <div className="oc-chiprow">
      <span className="oc-chiprow-label">{label}</span>
      <div className="oc-chiprow-chips">
        {options.map((o) => (
          <button key={o} className={`oc-fchip ${selected.has(o) ? 'on' : ''}`} onClick={() => onToggle(o)}>{o}</button>
        ))}
      </div>
    </div>
  );
}

const EMPTY_FILTERS = () => ({
  segment: new Set(), stage: new Set(), drip_status: new Set(),
  role: new Set(), tier: new Set(),
  verified: '', engaged: '', contact: '', org_id: '', firm: '',
});

export default function OutreachCRM() {
  const [stats, setStats] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [leads, setLeads] = useState([]);
  const [roles, setRoles] = useState([]);
  const [orgs, setOrgs] = useState([]);
  const [tierFacet, setTierFacet] = useState([]);

  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [q, setQ] = useState('');
  const [sort, setSort] = useState({ col: 'created_at', dir: 'desc' });
  const [grouped, setGrouped] = useState(false);
  const [expandedOrgs, setExpandedOrgs] = useState(() => new Set());

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [restricted, setRestricted] = useState(false);

  const [selected, setSelected] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [notesDraft, setNotesDraft] = useState('');

  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const [busyCampaign, setBusyCampaign] = useState(false);
  const [busyTest, setBusyTest] = useState(false);

  const [capDraft, setCapDraft] = useState('');
  const [winStart, setWinStart] = useState('');
  const [winEnd, setWinEnd] = useState('');

  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState('');
  const [importResult, setImportResult] = useState(null);
  const [importBusy, setImportBusy] = useState(false);

  const [rolesOpen, setRolesOpen] = useState(false);
  const [newRole, setNewRole] = useState('');

  const [flash, setFlash] = useState(null);
  const flashTimer = useRef(null);
  const showFlash = useCallback((ok, message) => {
    setFlash({ ok, message });
    clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(null), 4200);
  }, []);
  useEffect(() => () => clearTimeout(flashTimer.current), []);

  const loadStats = useCallback(async () => {
    try { setStats(await apiGet('/api/admin/marketing/stats')); }
    catch (e) { if (e.restricted) setRestricted(true); }
  }, []);
  const loadCfg = useCallback(async () => {
    try {
      const data = await apiGet('/api/admin/marketing/settings');
      setCfg(data);
      setCapDraft(String(data.settings?.daily_send_cap ?? ''));
      setWinStart(data.settings?.send_window_start == null ? '' : String(data.settings.send_window_start));
      setWinEnd(data.settings?.send_window_end == null ? '' : String(data.settings.send_window_end));
    } catch (e) { if (e.restricted) setRestricted(true); }
  }, []);
  const loadRoles = useCallback(async () => {
    try { const d = await apiGet('/api/admin/marketing/roles'); setRoles(d.roles || []); }
    catch (e) { if (e.restricted) setRestricted(true); }
  }, []);
  const loadOrgs = useCallback(async () => {
    try { const d = await apiGet('/api/admin/marketing/orgs'); setOrgs(d.orgs || []); }
    catch (e) { if (e.restricted) setRestricted(true); }
  }, []);

  const leadQuery = useMemo(() => {
    const p = new URLSearchParams();
    for (const k of ['segment', 'stage', 'drip_status', 'role', 'tier']) {
      const v = [...filters[k]];
      if (v.length) p.set(k, v.join(','));
    }
    if (filters.verified) p.set('verified', filters.verified);
    if (filters.engaged) p.set('engaged', filters.engaged);
    if (filters.contact) p.set('contact', filters.contact);
    if (filters.org_id) p.set('org_id', filters.org_id);
    if (filters.firm) p.set('firm', filters.firm);
    if (q.trim()) p.set('q', q.trim());
    if (sort.col) { p.set('sort', sort.col); p.set('dir', sort.dir); }
    return p.toString();
  }, [filters, q, sort]);

  const loadLeads = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const data = await apiGet(`/api/admin/marketing/leads?${leadQuery}`);
      const rows = data.leads || [];
      setLeads(rows);
      setTierFacet((prev) => {
        const s = new Set(prev);
        rows.forEach((l) => { if (l.tier) s.add(l.tier); });
        return [...s].sort();
      });
      setSelectedIds((prev) => {
        const shown = new Set(rows.map((l) => l.id));
        return new Set([...prev].filter((id) => shown.has(id)));
      });
    } catch (e) {
      if (e.restricted) setRestricted(true); else setError(e.message);
    } finally { setLoading(false); }
  }, [leadQuery]);

  useEffect(() => { loadStats(); loadCfg(); loadRoles(); loadOrgs(); }, [loadStats, loadCfg, loadRoles, loadOrgs]);
  useEffect(() => { loadLeads(); }, [loadLeads]);

  const refreshAll = useCallback(() => { loadLeads(); loadStats(); loadCfg(); loadOrgs(); }, [loadLeads, loadStats, loadCfg, loadOrgs]);

  // ── Campaign controls ──
  const patchSettings = async (body, okMsg) => {
    setBusyCampaign(true);
    try {
      const data = await apiSend('/api/admin/marketing/settings', 'PATCH', body);
      setCfg(data);
      setCapDraft(String(data.settings?.daily_send_cap ?? ''));
      setWinStart(data.settings?.send_window_start == null ? '' : String(data.settings.send_window_start));
      setWinEnd(data.settings?.send_window_end == null ? '' : String(data.settings.send_window_end));
      if (okMsg) showFlash(true, okMsg);
    } catch (e) { showFlash(false, e.message); }
    finally { setBusyCampaign(false); }
  };
  const toggleCampaign = () => {
    const next = !cfg?.settings?.campaign_active;
    patchSettings({ campaign_active: next }, next ? 'Campaign started.' : 'Campaign paused.');
  };
  // Send ONE test email to the on-file test inboxes only (server-locked; never
  // a real lead). Independent of the campaign/env gate — for pre-go-live review.
  const sendTestDrip = async () => {
    if (busyTest) return;
    setBusyTest(true);
    try {
      const r = await apiSend('/api/admin/marketing/test-drip', 'POST', { seq: 1 });
      const to = (r.recipients || []).join(', ');
      if (r.ok) showFlash(true, `Test email sent to ${to}. Check those inboxes.`);
      else if (r.reason === 'smtp') showFlash(false, `Test send failed — SMTP/Resend not configured on the server (nothing reached ${to}).`);
      else showFlash(false, r.reason === 'template' ? 'Test send failed — email template could not render.' : 'Test send failed.');
    } catch (e) { showFlash(false, e.message); }
    finally { setBusyTest(false); }
  };
  const saveCap = () => {
    const n = parseInt(capDraft, 10);
    if (Number.isNaN(n) || n < 0) { showFlash(false, 'Daily cap must be a non-negative whole number.'); return; }
    patchSettings({ daily_send_cap: n }, `Daily cap set to ${n}.`);
  };
  const saveWindow = () => {
    const s = winStart === '' ? null : parseInt(winStart, 10);
    const e = winEnd === '' ? null : parseInt(winEnd, 10);
    if ((s == null) !== (e == null)) { showFlash(false, 'Set both a start and an end hour, or clear both for "anytime".'); return; }
    patchSettings({ send_window_start: s, send_window_end: e },
      s == null ? 'Send window cleared (anytime).' : `Send window set to ${hourLabel(s)}–${hourLabel(e)} UTC.`);
  };

  // ── Filters ──
  const toggleFilter = (dim, val) => setFilters((prev) => {
    const next = new Set(prev[dim]);
    next.has(val) ? next.delete(val) : next.add(val);
    return { ...prev, [dim]: next };
  });
  const setFilterVal = (dim, val) => setFilters((prev) => ({ ...prev, [dim]: val }));
  const clearFilters = () => { setFilters(EMPTY_FILTERS()); setQ(''); };
  const activeFilterCount =
    ['segment', 'stage', 'drip_status', 'role', 'tier'].reduce((n, k) => n + filters[k].size, 0) +
    (filters.verified ? 1 : 0) + (filters.engaged ? 1 : 0) + (filters.contact ? 1 : 0) +
    (filters.org_id ? 1 : 0) + (filters.firm ? 1 : 0) + (q.trim() ? 1 : 0);

  const setSortCol = (col) => setSort((prev) =>
    prev.col === col ? { col, dir: prev.dir === 'asc' ? 'desc' : 'asc' } : { col, dir: 'desc' });

  // ── Lead actions ──
  const openDetail = async (id) => {
    setDetailLoading(true); setSelected({ lead: { id } });
    try {
      const data = await apiGet(`/api/admin/marketing/leads/${id}`);
      setSelected(data); setNotesDraft(data.lead?.notes || '');
    } catch (e) {
      if (e.restricted) setRestricted(true); else setError(e.message);
      setSelected(null);
    } finally { setDetailLoading(false); }
  };
  const patchLead = async (id, body) => {
    const data = await apiSend(`/api/admin/marketing/leads/${id}`, 'PATCH', body);
    setSelected((prev) => (prev && prev.lead?.id === id ? { ...prev, lead: data.lead } : prev));
    setNotesDraft(data.lead?.notes || '');
    loadLeads(); loadStats(); if (body.role || body.org_id || body.org) { loadRoles(); loadOrgs(); }
    return data.lead;
  };
  const setDrip = async (id, drip_status) => {
    try { await patchLead(id, { drip_status }); showFlash(true, `Lead ${drip_status === 'active' ? 'resumed' : drip_status}.`); }
    catch (e) { showFlash(false, e.message); }
  };
  const sendNext = async (id) => {
    try {
      const r = await apiSend(`/api/admin/marketing/leads/${id}/send-next`, 'POST', {});
      showFlash(!!r.ok, r.message || (r.ok ? 'Sent.' : 'Could not send.'));
      refreshAll();
      if (selected && selected.lead?.id === id) openDetail(id);
      return r;
    } catch (e) { showFlash(false, e.message); }
  };

  const toggleSelect = (id) => setSelectedIds((prev) => {
    const next = new Set(prev); next.has(id) ? next.delete(id) : next.add(id); return next;
  });
  const allShownSelected = leads.length > 0 && leads.every((l) => selectedIds.has(l.id));
  const toggleSelectAll = () => setSelectedIds((prev) =>
    (leads.length > 0 && leads.every((l) => prev.has(l.id))) ? new Set() : new Set(leads.map((l) => l.id)));

  const bulkAction = async (action, extra) => {
    const ids = [...selectedIds];
    if (ids.length === 0) return;
    setBusyCampaign(true);
    try {
      const r = await apiSend('/api/admin/marketing/leads/bulk', 'POST', { ids, action, ...(extra || {}) });
      showFlash(true, `${r.updated} lead${r.updated === 1 ? '' : 's'} updated (${action}).`);
      setSelectedIds(new Set()); refreshAll();
    } catch (e) { showFlash(false, e.message); }
    finally { setBusyCampaign(false); }
  };

  // ── Roles management ──
  const addRole = async () => {
    const label = newRole.trim();
    if (!label) return;
    try { await apiSend('/api/admin/marketing/roles', 'POST', { label }); setNewRole(''); loadRoles(); showFlash(true, `Role “${label}” added.`); }
    catch (e) { showFlash(false, e.message); }
  };
  const deleteRole = async (id, label) => {
    try { await apiSend(`/api/admin/marketing/roles/${id}`, 'DELETE'); loadRoles(); showFlash(true, `Role “${label}” removed.`); }
    catch (e) { showFlash(false, e.message); }
  };

  const submitImport = async () => {
    setImportBusy(true); setImportResult(null);
    try {
      const text = importText.trim();
      let body;
      if (text.startsWith('[') || text.startsWith('{')) {
        const parsed = JSON.parse(text);
        body = Array.isArray(parsed) ? { leads: parsed } : (parsed.leads ? parsed : { leads: [parsed] });
      } else { body = { csv: text }; }
      const result = await apiSend('/api/admin/marketing/leads', 'POST', body);
      setImportResult(result); refreshAll(); loadRoles();
    } catch (e) { setImportResult({ error: true, message: e.message }); }
    finally { setImportBusy(false); }
  };

  const toggleOrgExpand = (key) => setExpandedOrgs((prev) => {
    const next = new Set(prev); next.has(key) ? next.delete(key) : next.add(key); return next;
  });

  const groupedLeads = useMemo(() => {
    if (!grouped) return null;
    const m = new Map();
    for (const l of leads) {
      const key = l.org_name || '— No organization —';
      if (!m.has(key)) m.set(key, []);
      m.get(key).push(l);
    }
    return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [grouped, leads]);

  if (restricted) {
    return (
      <div className="oc-root"><style>{STYLES}</style>
        <div className="oc-restricted">
          <h2>Admin access required</h2>
          <p>The Outreach CRM is restricted to LexAmplify administrators. If this is a mistake, ask for your email to be added to <code>ADMIN_EMAILS</code>.</p>
        </div>
      </div>
    );
  }

  const s = cfg?.settings;
  const serverEnabled = cfg?.server_enabled;
  const campaignActive = !!s?.campaign_active;
  const roleOptions = roles.map((r) => r.label);

  const SortTh = ({ label, col, num }) => (
    <th className={`sortable ${num ? 'num' : ''} ${sort.col === col ? 'is-sorted' : ''}`} onClick={() => setSortCol(col)}>
      {label}{sort.col === col && <span className="oc-sortarrow">{sort.dir === 'asc' ? '▲' : '▼'}</span>}
    </th>
  );

  const renderRow = (l) => {
    const ds = l.drip_status || 'active';
    return (
      <tr key={l.id} onClick={() => openDetail(l.id)} className={`oc-row ${selectedIds.has(l.id) ? 'is-sel' : ''}`}>
        <td className="chk" onClick={(e) => e.stopPropagation()}>
          <input type="checkbox" checked={selectedIds.has(l.id)} onChange={() => toggleSelect(l.id)} aria-label={`Select ${l.name || l.id}`} />
        </td>
        <td className="oc-strong">{l.reachable && <span className="oc-reach-dot" title="Directly reachable (direct email / phone / mobile)" />}{l.name || '—'}{!l.verified && <span className="oc-noemail" title="No email on file">no email</span>}</td>
        <td className="oc-mono">{l.email || '—'}</td>
        <td>{l.org_name || l.firm || '—'}</td>
        <td>{l.role || '—'}</td>
        <td>{l.segment || '—'}</td>
        <td>{l.tier || '—'}</td>
        <td><StageBadge stage={l.stage} /></td>
        <td><DripBadge status={ds} /></td>
        <td className="num">{l.opens || 0}</td>
        <td className="num">{l.clicks || 0}</td>
        <td className="num">{l.sends || 0}</td>
        <td className="oc-muted">{fmtDate(l.last_activity)}</td>
        <td className="actions" onClick={(e) => e.stopPropagation()}>
          <div className="oc-rowacts">
            {ds === 'active'
              ? <button className="oc-ibtn" onClick={() => setDrip(l.id, 'paused')}>Pause</button>
              : <button className="oc-ibtn" onClick={() => setDrip(l.id, 'active')}>{ds === 'stopped' ? 'Reactivate' : 'Resume'}</button>}
            {ds !== 'stopped' && <button className="oc-ibtn danger" onClick={() => setDrip(l.id, 'stopped')}>Stop</button>}
            <button className="oc-ibtn accent" onClick={() => sendNext(l.id)}>Send next</button>
          </div>
        </td>
      </tr>
    );
  };

  const COLSPAN = 14;

  return (
    <div className="oc-root"><style>{STYLES}</style>
      <div className="oc-header">
        <div>
          <h1 className="oc-title">Outreach command center</h1>
          <p className="oc-subtitle">People &amp; organizations · dynamic roles · branded 7-email drip (0/3/7/14/21/30) · managed from here.</p>
        </div>
        <div className="oc-header-actions">
          <button className="oc-btn" onClick={() => setRolesOpen(true)}>Manage roles</button>
          <button className="oc-btn oc-btn-primary" onClick={() => { setImportOpen(true); setImportResult(null); setImportText(''); }}>Import leads</button>
        </div>
      </div>

      {/* Campaign control bar */}
      <div className="oc-control">
        <div className="oc-control-main">
          <button className={`oc-toggle ${campaignActive ? 'is-active' : ''}`} onClick={toggleCampaign} disabled={busyCampaign || !cfg}>
            <span className="oc-toggle-knob" />
            <span className="oc-toggle-label">{campaignActive ? 'Campaign running' : 'Campaign paused'}</span>
          </button>
          <button className="oc-btn" onClick={sendTestDrip} disabled={busyTest} title="Sends one email to the on-file test inboxes only — never a real lead.">
            {busyTest ? 'Sending test…' : 'Send test drip'}
          </button>
          <div className="oc-chips">
            <span className={`oc-chip ${serverEnabled ? 'ok' : 'warn'}`}><span className="oc-chip-dot" />{serverEnabled ? 'Engine enabled (server)' : 'Engine disabled at server level'}</span>
            <span className={`oc-chip ${campaignActive ? 'ok' : 'idle'}`}><span className="oc-chip-dot" />{campaignActive ? 'Active' : 'Paused'}</span>
            <span className="oc-chip idle"><span className="oc-chip-dot" />Cap {s ? s.daily_send_cap : '—'}/day · {cfg ? cfg.sent_today : 0} sent today</span>
            <span className="oc-chip idle"><span className="oc-chip-dot" />Window {s && s.send_window_start != null ? `${hourLabel(s.send_window_start)}–${hourLabel(s.send_window_end)} UTC` : 'Anytime'}</span>
          </div>
        </div>
        {!serverEnabled && (
          <div className="oc-gatewarn">
            The engine is turned off at the server level (<code>MARKETING_DRIP_ENABLED</code> is unset). Starting the campaign here won’t send anything until that
            environment flag is enabled on the server. Once it is, this Start/Pause toggle is your day-to-day control.
          </div>
        )}
        <div className="oc-control-row">
          <label className="oc-field oc-field-inline">
            <span>Daily send cap</span>
            <input type="number" min="0" className="oc-input oc-input-sm" value={capDraft} onChange={(e) => setCapDraft(e.target.value)} disabled={busyCampaign} />
            <button className="oc-btn oc-btn-sm" onClick={saveCap} disabled={busyCampaign}>Save</button>
          </label>
          <label className="oc-field oc-field-inline">
            <span>Send window (UTC)</span>
            <select className="oc-select oc-select-sm" value={winStart} onChange={(e) => setWinStart(e.target.value)} disabled={busyCampaign}>
              <option value="">—</option>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
            </select>
            <span className="oc-dash">to</span>
            <select className="oc-select oc-select-sm" value={winEnd} onChange={(e) => setWinEnd(e.target.value)} disabled={busyCampaign}>
              <option value="">—</option>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
            </select>
            <button className="oc-btn oc-btn-sm" onClick={saveWindow} disabled={busyCampaign}>Save</button>
          </label>
        </div>
      </div>

      {/* Stats */}
      <div className="oc-stats">
        <StatCard label="Emails sent" value={stats ? stats.sends_total : '—'} sub={stats ? `${stats.leads_sent} leads reached` : ''} />
        <StatCard label="Open rate" value={stats ? `${stats.open_rate}%` : '—'} sub={stats ? `${stats.leads_opened} opened` : ''} />
        <StatCard label="Click rate" value={stats ? `${stats.click_rate}%` : '—'} sub={stats ? `${stats.leads_clicked} clicked` : ''} />
        <StatCard label="Replies" value={stats ? stats.replied : '—'} sub={stats ? `${stats.reply_rate}% reply rate` : ''} />
        <StatCard label="Total leads" value={stats ? stats.total_leads : '—'} sub={stats ? `${stats.by_stage?.unsubscribed || 0} unsubscribed` : ''} />
      </div>

      {/* Filter bar */}
      <div className="oc-filterbar">
        <div className="oc-filter-top">
          <input className="oc-input oc-search" placeholder="Search name, email, firm, role…" value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="oc-select" value={filters.org_id} onChange={(e) => setFilterVal('org_id', e.target.value)}>
            <option value="">All organizations</option>
            {orgs.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.people})</option>)}
          </select>
          <div className="oc-seg">
            {[['', 'All'], ['true', 'Has email'], ['false', 'No email']].map(([v, lbl]) => (
              <button key={v} className={filters.verified === v ? 'on' : ''} onClick={() => setFilterVal('verified', v)}>{lbl}</button>
            ))}
          </div>
          <select className="oc-select" value={filters.engaged} onChange={(e) => setFilterVal('engaged', e.target.value)}>
            <option value="">Any engagement</option>
            <option value="opened">Opened</option>
            <option value="clicked">Clicked</option>
            <option value="none">No engagement</option>
          </select>
          <div className="oc-seg">
            {[['', 'Any contact'], ['reachable', 'Reachable'], ['direct_email', 'Direct email'], ['phone', 'Has phone']].map(([v, lbl]) => (
              <button key={v} className={filters.contact === v ? 'on' : ''} onClick={() => setFilterVal('contact', v)}>{lbl}</button>
            ))}
          </div>
          <div className="oc-viewtoggle">
            <button className={!grouped ? 'on' : ''} onClick={() => setGrouped(false)}>Flat</button>
            <button className={grouped ? 'on' : ''} onClick={() => setGrouped(true)}>By org</button>
          </div>
          {activeFilterCount > 0 && <button className="oc-btn oc-btn-sm oc-btn-ghost" onClick={clearFilters}>Clear ({activeFilterCount})</button>}
          <button className="oc-btn oc-btn-sm" onClick={refreshAll}>Refresh</button>
          <span className="oc-count">{leads.length} lead{leads.length !== 1 ? 's' : ''}</span>
        </div>
        <ChipRow label="Segment" options={SEGMENTS} selected={filters.segment} onToggle={(v) => toggleFilter('segment', v)} />
        <ChipRow label="Stage" options={STAGES} selected={filters.stage} onToggle={(v) => toggleFilter('stage', v)} />
        <ChipRow label="Drip" options={DRIP_STATUSES} selected={filters.drip_status} onToggle={(v) => toggleFilter('drip_status', v)} />
        <ChipRow label="Role" options={roleOptions} selected={filters.role} onToggle={(v) => toggleFilter('role', v)} />
        <ChipRow label="Tier" options={tierFacet} selected={filters.tier} onToggle={(v) => toggleFilter('tier', v)} />
      </div>

      {/* Bulk action bar */}
      {selectedIds.size > 0 && (
        <div className="oc-bulk">
          <span className="oc-bulk-count">{selectedIds.size} selected</span>
          <button className="oc-btn oc-btn-sm" onClick={() => bulkAction('resume')} disabled={busyCampaign}>Resume</button>
          <button className="oc-btn oc-btn-sm" onClick={() => bulkAction('pause')} disabled={busyCampaign}>Pause</button>
          <button className="oc-btn oc-btn-sm oc-btn-danger" onClick={() => bulkAction('stop')} disabled={busyCampaign}>Stop</button>
          <label className="oc-bulk-stage">Set stage
            <select className="oc-select oc-select-sm" defaultValue="" disabled={busyCampaign}
                    onChange={(e) => { if (e.target.value) { bulkAction('stage', { stage: e.target.value }); e.target.value = ''; } }}>
              <option value="">—</option>{STAGES.map((st) => <option key={st} value={st}>{st}</option>)}
            </select>
          </label>
          <button className="oc-btn oc-btn-sm oc-btn-ghost" onClick={() => setSelectedIds(new Set())}>Clear</button>
        </div>
      )}

      {error && <div className="oc-error">{error}</div>}

      {/* Leads table */}
      <div className="oc-table-wrap">
        <table className="oc-table">
          <thead>
            <tr>
              <th className="chk"><input type="checkbox" checked={allShownSelected} onChange={toggleSelectAll} aria-label="Select all" /></th>
              <SortTh label="Name" col="name" />
              <SortTh label="Email" col="email" />
              <SortTh label="Organization" col="org" />
              <SortTh label="Role" col="role" />
              <SortTh label="Segment" col="segment" />
              <SortTh label="Tier" col="tier" />
              <SortTh label="Stage" col="stage" />
              <SortTh label="Drip" col="drip_status" />
              <SortTh label="Opens" col="opens" num />
              <SortTh label="Clicks" col="clicks" num />
              <SortTh label="Sends" col="sends" num />
              <SortTh label="Last activity" col="last_activity" />
              <th className="actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={COLSPAN} className="oc-empty">Loading…</td></tr>
            ) : leads.length === 0 ? (
              <tr><td colSpan={COLSPAN} className="oc-empty">No leads match. Adjust filters, or use “Import leads”.</td></tr>
            ) : grouped ? (
              groupedLeads.map(([orgName, people]) => {
                const open = !expandedOrgs.has(orgName); // default expanded
                return (
                  <React.Fragment key={orgName}>
                    <tr className="oc-grouprow" onClick={() => toggleOrgExpand(orgName)}>
                      <td colSpan={COLSPAN}>
                        <span className="oc-grouptoggle">{open ? '▾' : '▸'}</span>
                        <span className="oc-groupname">{orgName}</span>
                        <span className="oc-groupcount">{people.length} {people.length === 1 ? 'person' : 'people'}</span>
                      </td>
                    </tr>
                    {open && people.map(renderRow)}
                  </React.Fragment>
                );
              })
            ) : leads.map(renderRow)}
          </tbody>
        </table>
      </div>

      {/* Detail drawer */}
      {selected && (
        <>
          <div className="oc-drawer-scrim" onClick={() => setSelected(null)} />
          <aside className="oc-drawer">
            {detailLoading || !selected.lead?.name && !selected.lead?.email && !selected.lead?.created_at ? (
              <div className="oc-empty" style={{ padding: 40 }}>Loading lead…</div>
            ) : (
              <LeadDetail payload={selected} notesDraft={notesDraft} setNotesDraft={setNotesDraft}
                onClose={() => setSelected(null)} onPatch={patchLead} onSetDrip={setDrip} onSendNext={sendNext}
                roleOptions={roleOptions} orgs={orgs} />
            )}
          </aside>
        </>
      )}

      {/* Manage roles modal */}
      {rolesOpen && (
        <>
          <div className="oc-drawer-scrim" onClick={() => setRolesOpen(false)} />
          <div className="oc-modal">
            <div className="oc-modal-head"><h3>Manage roles</h3><button className="oc-x" onClick={() => setRolesOpen(false)}>×</button></div>
            <p className="oc-hint">These labels populate the role picker. Leads keep their role text even if a label is removed.</p>
            <div className="oc-roleadd">
              <input className="oc-input" placeholder="New role label (e.g. Head of Litigation)" value={newRole}
                     onChange={(e) => setNewRole(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addRole()} />
              <button className="oc-btn oc-btn-primary" onClick={addRole} disabled={!newRole.trim()}>Add</button>
            </div>
            <div className="oc-rolelist">
              {roles.length === 0 ? <div className="oc-muted oc-small">No roles yet.</div> :
                roles.map((r) => (
                  <span key={r.id} className="oc-rolechip">{r.label}<button onClick={() => deleteRole(r.id, r.label)} title="Remove">×</button></span>
                ))}
            </div>
            <div className="oc-modal-foot"><button className="oc-btn" onClick={() => setRolesOpen(false)}>Done</button></div>
          </div>
        </>
      )}

      {/* Import modal */}
      {importOpen && (
        <>
          <div className="oc-drawer-scrim" onClick={() => !importBusy && setImportOpen(false)} />
          <div className="oc-modal">
            <div className="oc-modal-head"><h3>Import leads</h3><button className="oc-x" onClick={() => !importBusy && setImportOpen(false)}>×</button></div>
            <p className="oc-hint">
              Paste CSV with a header row (<code>email,name,firm,title,role,tier,org,direct_email,phone,mobile,linkedin_url,segment,source</code>) or a JSON array.
              Existing emails are skipped. People <b>without an email</b> (LinkedIn/phone-only) are allowed — give at least a <code>name</code>;
              they’re stored but never emailed. New leads start at stage <b>new</b>, drip <b>active</b>.
            </p>
            <textarea className="oc-textarea" rows={10}
              placeholder={'email,name,firm,segment,role,tier\nasha@example.com,Asha Mehta,Mehta & Co,solo,Managing Partner,A'}
              value={importText} onChange={(e) => setImportText(e.target.value)} />
            {importResult && (
              <div className={`oc-import-result ${importResult.error ? 'err' : ''}`}>
                {importResult.error ? `Error: ${importResult.message}`
                  : `Added ${importResult.added_count}, skipped ${importResult.skipped_count}${importResult.errors?.length ? `, ${importResult.errors.length} invalid` : ''}.`}
              </div>
            )}
            <div className="oc-modal-foot">
              <button className="oc-btn" onClick={() => setImportOpen(false)} disabled={importBusy}>Close</button>
              <button className="oc-btn oc-btn-primary" onClick={submitImport} disabled={importBusy || !importText.trim()}>{importBusy ? 'Importing…' : 'Import'}</button>
            </div>
          </div>
        </>
      )}

      {flash && <div className={`oc-flash ${flash.ok ? 'ok' : 'err'}`} onClick={() => setFlash(null)}>{flash.message}</div>}
    </div>
  );
}

function LeadDetail({ payload, notesDraft, setNotesDraft, onClose, onPatch, onSetDrip, onSendNext, roleOptions, orgs }) {
  const { lead, sends = [], timeline = [] } = payload;
  const [busy, setBusy] = useState(false);
  const [savedNote, setSavedNote] = useState(false);
  const [roleDraft, setRoleDraft] = useState(lead.role || '');
  const [contact, setContact] = useState({
    title: lead.title || '', direct_email: lead.direct_email || '',
    phone: lead.phone || '', mobile: lead.mobile || '', linkedin_url: lead.linkedin_url || '',
  });
  const [savedContact, setSavedContact] = useState(false);
  const ds = lead.drip_status || 'active';

  const run = async (body, after) => {
    setBusy(true);
    try { await onPatch(lead.id, body); if (after) after(); } finally { setBusy(false); }
  };

  return (
    <div className="oc-detail">
      <div className="oc-detail-head">
        <div>
          <div className="oc-detail-name">{lead.name || lead.email || `Lead #${lead.id}`}</div>
          <div className="oc-mono oc-muted">{lead.email || 'no email on file'}</div>
        </div>
        <button className="oc-x" onClick={onClose}>×</button>
      </div>

      <div className="oc-detail-badges">
        <StageBadge stage={lead.stage} />
        <DripBadge status={ds} />
        {!lead.verified && <span className="oc-badge" style={{ background: '#f1f1f2', color: '#8a8f94' }}>no email</span>}
      </div>

      <div className="oc-drip-ctl">
        {ds === 'active'
          ? <button className="oc-btn oc-btn-sm" onClick={() => onSetDrip(lead.id, 'paused')} disabled={busy}>Pause drip</button>
          : <button className="oc-btn oc-btn-sm" onClick={() => onSetDrip(lead.id, 'active')} disabled={busy}>{ds === 'stopped' ? 'Reactivate drip' : 'Resume drip'}</button>}
        {ds !== 'stopped' && <button className="oc-btn oc-btn-sm oc-btn-danger" onClick={() => onSetDrip(lead.id, 'stopped')} disabled={busy}>Stop drip</button>}
        <button className="oc-btn oc-btn-sm oc-btn-primary" onClick={() => onSendNext(lead.id)} disabled={busy || !lead.verified} title={lead.verified ? '' : 'No email on file'}>Send next now</button>
      </div>

      <div className="oc-detail-meta">
        <div><span>Organization</span>{lead.org_name || lead.firm || '—'}</div>
        {lead.phone && <div><span>Phone</span>{lead.phone}</div>}
        {lead.segment && <div><span>Segment</span>{lead.segment}</div>}
        {lead.tier && <div><span>Tier</span>{lead.tier}</div>}
        {lead.source && <div><span>Source</span>{lead.source}</div>}
        <div><span>Added</span>{fmtDate(lead.created_at)}</div>
        {lead.replied_from_seq != null && <div><span>Replied from</span>Email #{lead.replied_from_seq}</div>}
      </div>

      <div className="oc-contact">
        <div className="oc-section-title" style={{ margin: '0 0 8px' }}>Direct contact</div>
        <div className="oc-contact-grid">
          <label className="oc-field"><span>Title</span><input className="oc-input" value={contact.title} onChange={(e) => { setContact({ ...contact, title: e.target.value }); setSavedContact(false); }} /></label>
          <label className="oc-field"><span>Direct email</span><input className="oc-input" value={contact.direct_email} onChange={(e) => { setContact({ ...contact, direct_email: e.target.value }); setSavedContact(false); }} /></label>
          <label className="oc-field"><span>Phone</span><input className="oc-input" value={contact.phone} onChange={(e) => { setContact({ ...contact, phone: e.target.value }); setSavedContact(false); }} /></label>
          <label className="oc-field"><span>Mobile</span><input className="oc-input" value={contact.mobile} onChange={(e) => { setContact({ ...contact, mobile: e.target.value }); setSavedContact(false); }} /></label>
          <label className="oc-field oc-contact-wide"><span>LinkedIn URL</span><input className="oc-input" value={contact.linkedin_url} onChange={(e) => { setContact({ ...contact, linkedin_url: e.target.value }); setSavedContact(false); }} /></label>
        </div>
        <div className="oc-contact-foot">
          <span className="oc-badge" style={{ background: lead.reachable ? '#eafaef' : '#f1f1f2', color: lead.reachable ? '#1f8a3b' : '#8a8f94' }}>{lead.reachable ? 'Reachable' : 'No direct contact'}</span>
          {lead.enrichment_source && (
            <span className="oc-muted oc-small">
              via {lead.enrichment_source}{lead.enriched_at ? ` · ${fmtDate(lead.enriched_at)}` : ''}
              {lead.email_verified ? ' · email ✓' : ''}{lead.mobile_verified ? ' · mobile ✓' : ''}
            </span>
          )}
          <button className="oc-btn oc-btn-sm" onClick={() => run(contact, () => setSavedContact(true))} disabled={busy}>{savedContact ? 'Saved ✓' : 'Save contact'}</button>
        </div>
      </div>

      <div className="oc-detail-actions">
        <label className="oc-field">
          <span>Stage</span>
          <select value={lead.stage} onChange={(e) => run({ stage: e.target.value })} disabled={busy} className="oc-select">
            {STAGES.map((st) => <option key={st} value={st}>{st}</option>)}
          </select>
        </label>
        <button className="oc-btn oc-btn-primary" onClick={() => run({ mark_replied: true })} disabled={busy || lead.stage === 'replied'}>Mark replied</button>
      </div>

      <div className="oc-field">
        <span>Role</span>
        <div className="oc-role-edit">
          <input className="oc-input" list="oc-role-list" value={roleDraft} onChange={(e) => setRoleDraft(e.target.value)} placeholder="e.g. Managing Partner" />
          <datalist id="oc-role-list">{roleOptions.map((r) => <option key={r} value={r} />)}</datalist>
          <button className="oc-btn oc-btn-sm" onClick={() => run({ role: roleDraft })} disabled={busy || (roleDraft || '') === (lead.role || '')}>Save</button>
        </div>
      </div>

      <div className="oc-field">
        <span>Organization</span>
        <select className="oc-select" value={lead.org_id || ''} onChange={(e) => run({ org_id: e.target.value || null })} disabled={busy}>
          <option value="">— none —</option>
          {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      </div>

      <div className="oc-field">
        <span>Notes</span>
        <textarea className="oc-textarea" rows={3} value={notesDraft} onChange={(e) => { setNotesDraft(e.target.value); setSavedNote(false); }} />
        <button className="oc-btn oc-btn-sm" onClick={() => run({ notes: notesDraft }, () => setSavedNote(true))} disabled={busy}>{savedNote ? 'Saved ✓' : 'Save notes'}</button>
      </div>

      <div className="oc-section-title">Sends</div>
      {sends.length === 0 ? <div className="oc-muted oc-small">No emails sent yet.</div> : (
        <ul className="oc-sends">
          {sends.map((sd) => (
            <li key={sd.id}><span className="oc-seq">#{sd.seq_no}</span><span className="oc-send-subj">{sd.subject}</span>
              <span className={`oc-send-status ${sd.status}`}>{sd.status}</span><span className="oc-muted oc-small">{fmtDate(sd.created_at)}</span></li>
          ))}
        </ul>
      )}

      <div className="oc-section-title">Event timeline</div>
      {timeline.length === 0 ? <div className="oc-muted oc-small">No engagement events recorded.</div> : (
        <ul className="oc-timeline">
          {timeline.map((t) => (
            <li key={t.id}><span className={`oc-ev oc-ev-${t.event_type}`}>{t.event_type}</span>
              {t.seq_no != null && <span className="oc-seq">#{t.seq_no}</span>}
              {t.url && <a href={t.url} target="_blank" rel="noreferrer" className="oc-ev-url">{t.url}</a>}
              <span className="oc-muted oc-small">{fmtDate(t.created_at)}</span></li>
          ))}
        </ul>
      )}
    </div>
  );
}

const STYLES = `
.oc-root{ padding:28px 32px 60px; max-width:1360px; margin:0 auto; color:#1c2024; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif; background:transparent; }
.oc-root *{ box-sizing:border-box; }
.oc-header{ display:flex; align-items:flex-start; justify-content:space-between; gap:16px; margin-bottom:18px; }
.oc-header-actions{ display:flex; gap:10px; }
.oc-title{ font-size:24px; font-weight:700; margin:0 0 4px; letter-spacing:-0.3px; }
.oc-subtitle{ font-size:13px; color:#5c6366; margin:0; }

.oc-control{ background:#fff; border:1px solid #e6e8ea; border-radius:14px; padding:16px 18px; margin-bottom:16px; }
.oc-control-main{ display:flex; align-items:center; gap:18px; flex-wrap:wrap; }
.oc-toggle{ display:inline-flex; align-items:center; gap:10px; border:1px solid #d7dadd; background:#f6f7f8; border-radius:999px; padding:6px 16px 6px 7px; cursor:pointer; font-size:13.5px; font-weight:700; color:#5c6366; transition:all .18s ease; }
.oc-toggle:hover:not(:disabled){ border-color:#b9bdc1; }
.oc-toggle:disabled{ opacity:.6; cursor:not-allowed; }
.oc-toggle-knob{ width:22px; height:22px; border-radius:50%; background:#b0b4b8; box-shadow:0 1px 2px rgba(0,0,0,.2); transition:background .18s ease; }
.oc-toggle.is-active{ background:#eafaef; border-color:#bfe8c6; color:#1f8a3b; }
.oc-toggle.is-active .oc-toggle-knob{ background:${ACCENT}; }
.oc-chips{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.oc-chip{ display:inline-flex; align-items:center; gap:6px; font-size:11.5px; font-weight:600; padding:4px 10px; border-radius:20px; background:#f1f1f2; color:#8a8f94; }
.oc-chip-dot{ width:6px; height:6px; border-radius:50%; background:currentColor; }
.oc-chip.ok{ background:#eafaef; color:#1f8a3b; }
.oc-chip.warn{ background:#fdecec; color:#b5302b; }
.oc-chip.idle{ background:#eef1f4; color:#5c6366; }
.oc-gatewarn{ margin-top:12px; background:#fff8e8; border:1px solid #f3e0b0; color:#8a6516; border-radius:10px; padding:10px 13px; font-size:12.5px; line-height:1.5; }
.oc-gatewarn code{ background:#f3e6c4; padding:1px 5px; border-radius:5px; font-size:11.5px; }
.oc-control-row{ display:flex; align-items:center; gap:24px; flex-wrap:wrap; margin-top:14px; padding-top:14px; border-top:1px solid #eef1f4; }
.oc-field-inline{ flex-direction:row !important; align-items:center; gap:8px; }
.oc-field-inline > span{ font-size:11.5px !important; color:#5c6366; font-weight:600; }
.oc-dash{ font-size:12px; color:#9aa0a6; }
.oc-input{ border:1px solid #d7dadd; border-radius:8px; padding:7px 10px; font-size:13px; background:#fff; color:#1c2024; }
.oc-input-sm{ width:72px; padding:5px 8px; }
.oc-input:focus,.oc-select:focus,.oc-textarea:focus{ outline:none; border-color:${ACCENT}; }

.oc-stats{ display:grid; grid-template-columns:repeat(5,1fr); gap:12px; margin-bottom:16px; }
@media(max-width:900px){ .oc-stats{ grid-template-columns:repeat(2,1fr); } }
.oc-stat{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; padding:16px 18px; }
.oc-stat-val{ font-size:26px; font-weight:700; line-height:1.1; letter-spacing:-0.5px; }
.oc-stat-label{ font-size:12px; color:#5c6366; margin-top:4px; font-weight:600; }
.oc-stat-sub{ font-size:11px; color:#9aa0a6; margin-top:2px; }

.oc-filterbar{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; padding:12px 16px; margin-bottom:14px; display:flex; flex-direction:column; gap:9px; }
.oc-filter-top{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.oc-search{ min-width:220px; flex:1 1 220px; }
.oc-select{ border:1px solid #d7dadd; border-radius:8px; padding:7px 10px; font-size:13px; background:#fff; color:#1c2024; cursor:pointer; }
.oc-select-sm{ padding:5px 8px; font-size:12.5px; }
.oc-count{ margin-left:auto; font-size:12.5px; color:#9aa0a6; }
.oc-seg,.oc-viewtoggle{ display:inline-flex; border:1px solid #d7dadd; border-radius:8px; overflow:hidden; }
.oc-seg button,.oc-viewtoggle button{ border:none; background:#fff; color:#5c6366; font-size:12.5px; font-weight:600; padding:6px 11px; cursor:pointer; border-right:1px solid #e6e8ea; }
.oc-seg button:last-child,.oc-viewtoggle button:last-child{ border-right:none; }
.oc-seg button.on,.oc-viewtoggle button.on{ background:${ACCENT}; color:#fff; }
.oc-chiprow{ display:flex; align-items:center; gap:10px; }
.oc-chiprow-label{ font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:.04em; color:#9aa0a6; width:64px; flex:none; }
.oc-chiprow-chips{ display:flex; gap:6px; flex-wrap:wrap; }
.oc-fchip{ border:1px solid #e0e3e6; background:#fff; color:#5c6366; border-radius:20px; padding:3px 11px; font-size:12px; font-weight:600; cursor:pointer; text-transform:capitalize; transition:all .14s ease; }
.oc-fchip:hover{ border-color:#b9bdc1; }
.oc-fchip.on{ background:#eafaef; border-color:#bfe8c6; color:#1f8a3b; }

.oc-bulk{ display:flex; align-items:center; gap:10px; background:#f3f9f4; border:1px solid #cdeccf; border-radius:10px; padding:9px 14px; margin-bottom:12px; flex-wrap:wrap; }
.oc-bulk-count{ font-size:12.5px; font-weight:700; color:#1f8a3b; }
.oc-bulk-stage{ display:inline-flex; align-items:center; gap:6px; font-size:12px; color:#5c6366; font-weight:600; }

.oc-btn{ border:1px solid #d7dadd; background:#fff; color:#1c2024; border-radius:8px; padding:7px 14px; font-size:13px; font-weight:600; cursor:pointer; transition:border-color .15s ease,background .15s ease,color .15s ease; }
.oc-btn:hover:not(:disabled){ border-color:${ACCENT}; color:${ACCENT}; }
.oc-btn:disabled{ opacity:.5; cursor:not-allowed; }
.oc-btn-primary{ background:${ACCENT}; border-color:${ACCENT}; color:#fff; }
.oc-btn-primary:hover:not(:disabled){ background:#2c9a2b; border-color:#2c9a2b; color:#fff; }
.oc-btn-danger{ color:#b5302b; }
.oc-btn-danger:hover:not(:disabled){ border-color:#d64541; color:#b5302b; background:#fdf4f3; }
.oc-btn-ghost{ border-color:transparent; background:transparent; color:#8a8f94; }
.oc-btn-sm{ padding:5px 10px; font-size:12px; }

.oc-error{ background:#fdecec; color:#b5302b; border:1px solid #f3c7c5; border-radius:8px; padding:10px 14px; font-size:13px; margin-bottom:12px; }

.oc-table-wrap{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; overflow-x:auto; }
.oc-table{ width:100%; border-collapse:collapse; font-size:13px; min-width:1100px; }
.oc-table th{ text-align:left; padding:11px 12px; color:#8a8f94; font-weight:600; font-size:11.5px; text-transform:uppercase; letter-spacing:.03em; border-bottom:1px solid #eef1f4; background:#fafbfc; white-space:nowrap; }
.oc-table th.sortable{ cursor:pointer; user-select:none; }
.oc-table th.sortable:hover{ color:#5c6366; }
.oc-table th.is-sorted{ color:${ACCENT}; }
.oc-sortarrow{ font-size:9px; margin-left:3px; }
.oc-table th.num, .oc-table td.num{ text-align:right; }
.oc-table th.chk, .oc-table td.chk{ width:34px; text-align:center; padding-left:12px; padding-right:4px; }
.oc-table th.actions, .oc-table td.actions{ text-align:right; white-space:nowrap; }
.oc-table td{ padding:11px 12px; border-bottom:1px solid #f2f4f6; }
.oc-table input[type=checkbox]{ cursor:pointer; width:15px; height:15px; accent-color:${ACCENT}; }
.oc-row{ cursor:pointer; }
.oc-row:hover{ background:#f7fbf8; }
.oc-row.is-sel{ background:#f3f9f4; }
.oc-table tr:last-child td{ border-bottom:none; }
.oc-grouprow{ cursor:pointer; background:#fafbfc; }
.oc-grouprow:hover{ background:#f3f9f4; }
.oc-grouprow td{ padding:9px 14px; font-weight:700; }
.oc-grouptoggle{ color:#9aa0a6; margin-right:8px; }
.oc-groupname{ color:#1c2024; }
.oc-groupcount{ margin-left:10px; font-size:11.5px; font-weight:600; color:#9aa0a6; }
.oc-strong{ font-weight:600; }
.oc-noemail{ display:inline-block; margin-left:7px; font-size:10px; font-weight:600; color:#8a8f94; background:#f1f1f2; padding:1px 6px; border-radius:10px; text-transform:uppercase; letter-spacing:.03em; }
.oc-reach-dot{ display:inline-block; width:7px; height:7px; border-radius:50%; background:${ACCENT}; margin-right:7px; vertical-align:middle; }
.oc-mono{ font-family:'IBM Plex Mono',ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }
.oc-muted{ color:#9aa0a6; }
.oc-small{ font-size:11.5px; }
.oc-empty{ text-align:center; color:#9aa0a6; padding:40px 20px; font-size:13.5px; }

.oc-rowacts{ display:inline-flex; gap:5px; justify-content:flex-end; }
.oc-ibtn{ border:1px solid #e0e3e6; background:#fff; color:#5c6366; border-radius:6px; padding:4px 8px; font-size:11.5px; font-weight:600; cursor:pointer; transition:all .14s ease; white-space:nowrap; }
.oc-ibtn:hover{ border-color:#b9bdc1; color:#1c2024; }
.oc-ibtn.accent:hover{ border-color:${ACCENT}; color:${ACCENT}; }
.oc-ibtn.danger:hover{ border-color:#d64541; color:#b5302b; }

.oc-badge{ display:inline-flex; align-items:center; gap:6px; padding:3px 9px; border-radius:20px; font-size:11.5px; font-weight:600; text-transform:capitalize; }
.oc-dot{ width:6px; height:6px; border-radius:50%; }

.oc-drawer-scrim{ position:fixed; inset:0; background:rgba(20,24,28,.28); z-index:60; }
.oc-drawer{ position:fixed; top:0; right:0; bottom:0; width:min(480px,94vw); background:#fff; border-left:1px solid #e6e8ea; box-shadow:-10px 0 40px rgba(0,0,0,.12); z-index:61; overflow-y:auto; }
.oc-detail{ padding:22px 24px 40px; }
.oc-detail-head{ display:flex; align-items:flex-start; justify-content:space-between; margin-bottom:12px; }
.oc-detail-name{ font-size:18px; font-weight:700; }
.oc-detail-badges{ display:flex; gap:8px; margin-bottom:14px; flex-wrap:wrap; }
.oc-drip-ctl{ display:flex; gap:8px; flex-wrap:wrap; margin-bottom:16px; padding-bottom:16px; border-bottom:1px solid #eef1f4; }
.oc-x{ background:none; border:none; font-size:24px; line-height:1; color:#9aa0a6; cursor:pointer; padding:0 4px; }
.oc-x:hover{ color:#1c2024; }
.oc-detail-meta{ display:grid; grid-template-columns:1fr 1fr; gap:8px 16px; background:#fafbfc; border:1px solid #eef1f4; border-radius:10px; padding:12px 14px; margin-bottom:16px; font-size:13px; }
.oc-detail-meta div span{ display:block; font-size:10.5px; text-transform:uppercase; letter-spacing:.04em; color:#9aa0a6; margin-bottom:1px; }
.oc-detail-actions{ display:flex; align-items:flex-end; gap:12px; margin-bottom:16px; }
.oc-field{ display:flex; flex-direction:column; gap:4px; font-size:12px; font-weight:600; color:#5c6366; margin-bottom:14px; }
.oc-field > span{ font-size:11px; }
.oc-role-edit{ display:flex; gap:8px; align-items:center; }
.oc-role-edit .oc-input{ flex:1; }
.oc-contact{ margin-bottom:16px; padding-bottom:16px; border-bottom:1px solid #eef1f4; }
.oc-contact-grid{ display:grid; grid-template-columns:1fr 1fr; gap:10px 14px; }
.oc-contact-grid .oc-field{ margin-bottom:0; }
.oc-contact-grid .oc-input{ width:100%; }
.oc-contact-wide{ grid-column:1 / -1; }
.oc-contact-foot{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-top:10px; }
.oc-contact-foot .oc-btn{ margin-left:auto; }
.oc-textarea{ border:1px solid #d7dadd; border-radius:8px; padding:9px 11px; font-size:13px; font-family:inherit; resize:vertical; width:100%; color:#1c2024; }
.oc-section-title{ font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:.04em; color:#8a8f94; margin:22px 0 8px; }
.oc-sends{ list-style:none; padding:0; margin:0; display:flex; flex-direction:column; gap:6px; }
.oc-sends li{ display:flex; align-items:center; gap:8px; font-size:12.5px; }
.oc-send-subj{ flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.oc-send-status{ font-size:11px; font-weight:600; padding:1px 7px; border-radius:12px; }
.oc-send-status.sent{ background:#eafaef; color:#1f8a3b; }
.oc-send-status.failed{ background:#fdecec; color:#b5302b; }
.oc-seq{ font-family:'IBM Plex Mono',monospace; font-size:11px; color:#5c6366; background:#eef1f4; padding:1px 6px; border-radius:6px; }
.oc-timeline{ list-style:none; padding:0; margin:0; display:flex; flex-direction:column; gap:7px; }
.oc-timeline li{ display:flex; align-items:center; gap:8px; font-size:12.5px; flex-wrap:wrap; }
.oc-ev{ font-weight:600; font-size:11px; padding:2px 8px; border-radius:12px; text-transform:capitalize; background:#eef1f4; color:#5c6366; }
.oc-ev-opened{ background:#fff6e6; color:#b4791b; }
.oc-ev-clicked{ background:#eafaef; color:#1f8a3b; }
.oc-ev-delivered{ background:#eaf0f6; color:#3b6ea5; }
.oc-ev-bounced,.oc-ev-complained{ background:#fdecec; color:#b5302b; }
.oc-ev-url{ color:#3b6ea5; font-size:11.5px; text-decoration:none; overflow:hidden; text-overflow:ellipsis; max-width:220px; white-space:nowrap; }
.oc-ev-url:hover{ text-decoration:underline; }

.oc-modal{ position:fixed; top:50%; left:50%; transform:translate(-50%,-50%); width:min(560px,94vw); background:#fff; border:1px solid #e6e8ea; border-radius:14px; box-shadow:0 20px 60px rgba(0,0,0,.2); z-index:61; padding:22px 24px; }
.oc-modal-head{ display:flex; align-items:center; justify-content:space-between; margin-bottom:6px; }
.oc-modal-head h3{ margin:0; font-size:17px; }
.oc-hint{ font-size:12.5px; color:#5c6366; line-height:1.5; margin:4px 0 12px; }
.oc-hint code, .oc-restricted code, .oc-gatewarn code{ background:#eef1f4; padding:1px 5px; border-radius:5px; font-size:11.5px; }
.oc-modal-foot{ display:flex; justify-content:flex-end; gap:10px; margin-top:14px; }
.oc-import-result{ margin-top:10px; font-size:13px; background:#eafaef; color:#1f8a3b; border:1px solid #cdeccf; border-radius:8px; padding:9px 12px; }
.oc-import-result.err{ background:#fdecec; color:#b5302b; border-color:#f3c7c5; }
.oc-roleadd{ display:flex; gap:8px; margin-bottom:14px; }
.oc-roleadd .oc-input{ flex:1; }
.oc-rolelist{ display:flex; gap:7px; flex-wrap:wrap; }
.oc-rolechip{ display:inline-flex; align-items:center; gap:6px; background:#eef1f4; color:#1c2024; border-radius:20px; padding:4px 6px 4px 11px; font-size:12.5px; font-weight:600; }
.oc-rolechip button{ border:none; background:#d7dadd; color:#fff; border-radius:50%; width:16px; height:16px; line-height:1; font-size:12px; cursor:pointer; display:inline-flex; align-items:center; justify-content:center; }
.oc-rolechip button:hover{ background:#d64541; }

.oc-restricted{ max-width:520px; margin:12vh auto; text-align:center; }
.oc-restricted h2{ font-size:20px; margin-bottom:8px; }
.oc-restricted p{ color:#5c6366; font-size:14px; line-height:1.55; }

.oc-flash{ position:fixed; right:22px; bottom:22px; z-index:80; max-width:360px; padding:12px 16px; border-radius:10px; font-size:13px; font-weight:500; line-height:1.45; box-shadow:0 10px 34px rgba(0,0,0,.18); cursor:pointer; }
.oc-flash.ok{ background:#eafaef; color:#14702f; border:1px solid #bfe8c6; }
.oc-flash.err{ background:#fdecec; color:#b5302b; border:1px solid #f3c7c5; }
`;
