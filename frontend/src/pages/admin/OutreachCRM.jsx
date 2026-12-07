import React, { useState, useEffect, useCallback, useRef } from 'react';

/**
 * frontend/src/pages/admin/OutreachCRM.jsx
 *
 * Founder-only command center for the outreach email sequence. Full control
 * over the campaign and every lead from this screen — no SSH / no env edits
 * for day-to-day operation:
 *
 *   • Campaign control bar — master Start/Pause, daily send cap, optional send
 *     window, and a clear read-out of the TWO-LEVEL gate:
 *        1. server level  — MARKETING_DRIP_ENABLED (set in the environment).
 *                           If OFF, the engine is inert no matter what the UI
 *                           says, and we show "engine disabled at server level".
 *        2. app level      — the Start/Pause toggle persisted in the DB. This
 *                           is the day-to-day control once the server flag is on.
 *   • Per-lead controls — Pause / Resume / Stop a lead's drip, "Send next now"
 *     (manual nudge), stage edit, mark-replied, notes.
 *   • Bulk actions — select rows → pause / resume / stop / change stage.
 *   • Detail drawer — drip status, send history, full event timeline.
 *
 * Backend (all @admin_required unless noted):
 *   GET   /api/admin/marketing/stats
 *   GET   /api/admin/marketing/settings
 *   PATCH /api/admin/marketing/settings           (campaign_active / cap / window)
 *   GET   /api/admin/marketing/leads?stage=&segment=
 *   GET   /api/admin/marketing/leads/:id
 *   POST  /api/admin/marketing/leads              (import — JSON array or CSV)
 *   PATCH /api/admin/marketing/leads/:id          (stage / notes / replied / drip_status)
 *   POST  /api/admin/marketing/leads/bulk         (pause|resume|stop|stage)
 *   POST  /api/admin/marketing/leads/:id/send-next
 *
 * Design: light background only, single green accent (#34b233), no gradients.
 * Auth cookie + CSRF are attached globally by utils/authFetch.js's fetch patch.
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

export default function OutreachCRM() {
  const [stats, setStats] = useState(null);
  const [cfg, setCfg] = useState(null);           // { settings, server_enabled, sent_today, cap_remaining }
  const [leads, setLeads] = useState([]);
  const [stage, setStage] = useState('');
  const [segment, setSegment] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [restricted, setRestricted] = useState(false);

  const [selected, setSelected] = useState(null);     // detail payload
  const [detailLoading, setDetailLoading] = useState(false);
  const [notesDraft, setNotesDraft] = useState('');

  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const [busyCampaign, setBusyCampaign] = useState(false);

  // Editable campaign-control drafts, synced from cfg when it (re)loads.
  const [capDraft, setCapDraft] = useState('');
  const [winStart, setWinStart] = useState('');
  const [winEnd, setWinEnd] = useState('');

  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState('');
  const [importResult, setImportResult] = useState(null);
  const [importBusy, setImportBusy] = useState(false);

  const [flash, setFlash] = useState(null);           // { ok, message }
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

  const loadLeads = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const qs = new URLSearchParams();
      if (stage) qs.set('stage', stage);
      if (segment) qs.set('segment', segment);
      const data = await apiGet(`/api/admin/marketing/leads?${qs.toString()}`);
      setLeads(data.leads || []);
      // Drop any selection that is no longer in view.
      setSelectedIds((prev) => {
        const shown = new Set((data.leads || []).map((l) => l.id));
        const next = new Set([...prev].filter((id) => shown.has(id)));
        return next;
      });
    } catch (e) {
      if (e.restricted) setRestricted(true); else setError(e.message);
    } finally { setLoading(false); }
  }, [stage, segment]);

  useEffect(() => { loadStats(); loadCfg(); }, [loadStats, loadCfg]);
  useEffect(() => { loadLeads(); }, [loadLeads]);

  const refreshAll = useCallback(() => { loadLeads(); loadStats(); loadCfg(); }, [loadLeads, loadStats, loadCfg]);

  // ── Campaign controls ──────────────────────────────────────────────────
  const patchSettings = async (body, okMsg) => {
    setBusyCampaign(true);
    try {
      const data = await apiSend('/api/admin/marketing/settings', 'PATCH', body);
      setCfg(data);
      setCapDraft(String(data.settings?.daily_send_cap ?? ''));
      setWinStart(data.settings?.send_window_start == null ? '' : String(data.settings.send_window_start));
      setWinEnd(data.settings?.send_window_end == null ? '' : String(data.settings.send_window_end));
      if (okMsg) showFlash(true, okMsg);
    } catch (e) {
      showFlash(false, e.message);
    } finally { setBusyCampaign(false); }
  };

  const toggleCampaign = () => {
    const next = !cfg?.settings?.campaign_active;
    patchSettings({ campaign_active: next }, next ? 'Campaign started.' : 'Campaign paused.');
  };
  const saveCap = () => {
    const n = parseInt(capDraft, 10);
    if (Number.isNaN(n) || n < 0) { showFlash(false, 'Daily cap must be a non-negative whole number.'); return; }
    patchSettings({ daily_send_cap: n }, `Daily cap set to ${n}.`);
  };
  const saveWindow = () => {
    // Both or neither — an incomplete window clears to "anytime".
    const s = winStart === '' ? null : parseInt(winStart, 10);
    const e = winEnd === '' ? null : parseInt(winEnd, 10);
    if ((s == null) !== (e == null)) { showFlash(false, 'Set both a start and an end hour, or clear both for "anytime".'); return; }
    patchSettings(
      { send_window_start: s, send_window_end: e },
      s == null ? 'Send window cleared (anytime).' : `Send window set to ${hourLabel(s)}–${hourLabel(e)} UTC.`,
    );
  };

  // ── Lead row + bulk actions ────────────────────────────────────────────
  const openDetail = async (id) => {
    setDetailLoading(true); setSelected({ lead: { id } });
    try {
      const data = await apiGet(`/api/admin/marketing/leads/${id}`);
      setSelected(data);
      setNotesDraft(data.lead?.notes || '');
    } catch (e) {
      if (e.restricted) setRestricted(true); else setError(e.message);
      setSelected(null);
    } finally { setDetailLoading(false); }
  };

  const patchLead = async (id, body) => {
    const data = await apiSend(`/api/admin/marketing/leads/${id}`, 'PATCH', body);
    setSelected((prev) => (prev && prev.lead?.id === id ? { ...prev, lead: data.lead } : prev));
    setNotesDraft(data.lead?.notes || '');
    loadLeads(); loadStats();
    return data.lead;
  };

  const setDrip = async (id, drip_status) => {
    try {
      await patchLead(id, { drip_status });
      showFlash(true, `Lead ${drip_status === 'active' ? 'resumed' : drip_status}.`);
    } catch (e) { showFlash(false, e.message); }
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

  const toggleSelect = (id) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  };
  const allShownSelected = leads.length > 0 && leads.every((l) => selectedIds.has(l.id));
  const toggleSelectAll = () => {
    setSelectedIds((prev) => {
      if (leads.length > 0 && leads.every((l) => prev.has(l.id))) return new Set();
      return new Set(leads.map((l) => l.id));
    });
  };

  const bulkAction = async (action, extra) => {
    const ids = [...selectedIds];
    if (ids.length === 0) return;
    setBusyCampaign(true);
    try {
      const r = await apiSend('/api/admin/marketing/leads/bulk', 'POST', { ids, action, ...(extra || {}) });
      showFlash(true, `${r.updated} lead${r.updated === 1 ? '' : 's'} updated (${action}).`);
      setSelectedIds(new Set());
      refreshAll();
    } catch (e) { showFlash(false, e.message); }
    finally { setBusyCampaign(false); }
  };

  const submitImport = async () => {
    setImportBusy(true); setImportResult(null);
    try {
      const text = importText.trim();
      let body;
      if (text.startsWith('[') || text.startsWith('{')) {
        const parsed = JSON.parse(text);
        body = Array.isArray(parsed) ? { leads: parsed } : (parsed.leads ? parsed : { leads: [parsed] });
      } else {
        body = { csv: text };
      }
      const result = await apiSend('/api/admin/marketing/leads', 'POST', body);
      setImportResult(result);
      refreshAll();
    } catch (e) {
      setImportResult({ error: true, message: e.message });
    } finally { setImportBusy(false); }
  };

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

  return (
    <div className="oc-root"><style>{STYLES}</style>
      <div className="oc-header">
        <div>
          <h1 className="oc-title">Outreach command center</h1>
          <p className="oc-subtitle">Branded 7-email drip · cadence 0/3/7/14/21/30 days · managed entirely from here.</p>
        </div>
        <button className="oc-btn oc-btn-primary" onClick={() => { setImportOpen(true); setImportResult(null); setImportText(''); }}>
          Import leads
        </button>
      </div>

      {/* ── Campaign control bar ─────────────────────────────────────────── */}
      <div className="oc-control">
        <div className="oc-control-main">
          <button
            className={`oc-toggle ${campaignActive ? 'is-active' : ''}`}
            onClick={toggleCampaign}
            disabled={busyCampaign || !cfg}
            title={campaignActive ? 'Pause all sending' : 'Start the campaign'}
          >
            <span className="oc-toggle-knob" />
            <span className="oc-toggle-label">{campaignActive ? 'Campaign running' : 'Campaign paused'}</span>
          </button>

          <div className="oc-chips">
            <span className={`oc-chip ${serverEnabled ? 'ok' : 'warn'}`}>
              <span className="oc-chip-dot" />
              {serverEnabled ? 'Engine enabled (server)' : 'Engine disabled at server level'}
            </span>
            <span className={`oc-chip ${campaignActive ? 'ok' : 'idle'}`}>
              <span className="oc-chip-dot" />
              {campaignActive ? 'Active' : 'Paused'}
            </span>
            <span className="oc-chip idle">
              <span className="oc-chip-dot" />
              Cap {s ? s.daily_send_cap : '—'}/day · {cfg ? cfg.sent_today : 0} sent today
            </span>
            <span className="oc-chip idle">
              <span className="oc-chip-dot" />
              Window {s && s.send_window_start != null ? `${hourLabel(s.send_window_start)}–${hourLabel(s.send_window_end)} UTC` : 'Anytime'}
            </span>
          </div>
        </div>

        {!serverEnabled && (
          <div className="oc-gatewarn">
            The engine is turned off at the server level (<code>MARKETING_DRIP_ENABLED</code> is unset). Starting the
            campaign here won’t send anything until that environment flag is enabled on the server. Once it is, this
            Start/Pause toggle is your day-to-day control.
          </div>
        )}

        <div className="oc-control-row">
          <label className="oc-field oc-field-inline">
            <span>Daily send cap</span>
            <input type="number" min="0" className="oc-input oc-input-sm" value={capDraft}
                   onChange={(e) => setCapDraft(e.target.value)} disabled={busyCampaign} />
            <button className="oc-btn oc-btn-sm" onClick={saveCap} disabled={busyCampaign}>Save</button>
          </label>
          <label className="oc-field oc-field-inline">
            <span>Send window (UTC)</span>
            <select className="oc-select oc-select-sm" value={winStart} onChange={(e) => setWinStart(e.target.value)} disabled={busyCampaign}>
              <option value="">—</option>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
            </select>
            <span className="oc-dash">to</span>
            <select className="oc-select oc-select-sm" value={winEnd} onChange={(e) => setWinEnd(e.target.value)} disabled={busyCampaign}>
              <option value="">—</option>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
            </select>
            <button className="oc-btn oc-btn-sm" onClick={saveWindow} disabled={busyCampaign}>Save</button>
          </label>
        </div>
      </div>

      {/* Stats header */}
      <div className="oc-stats">
        <StatCard label="Emails sent" value={stats ? stats.sends_total : '—'} sub={stats ? `${stats.leads_sent} leads reached` : ''} />
        <StatCard label="Open rate" value={stats ? `${stats.open_rate}%` : '—'} sub={stats ? `${stats.leads_opened} opened` : ''} />
        <StatCard label="Click rate" value={stats ? `${stats.click_rate}%` : '—'} sub={stats ? `${stats.leads_clicked} clicked` : ''} />
        <StatCard label="Replies" value={stats ? stats.replied : '—'} sub={stats ? `${stats.reply_rate}% reply rate` : ''} />
        <StatCard label="Total leads" value={stats ? stats.total_leads : '—'} sub={stats ? `${stats.by_stage?.unsubscribed || 0} unsubscribed` : ''} />
      </div>

      {/* Per-email funnel */}
      {stats?.funnel && (
        <div className="oc-funnel">
          {stats.funnel.map((f) => (
            <div key={f.seq} className="oc-funnel-step" title={f.subject}>
              <div className="oc-funnel-seq">Email {f.seq}</div>
              <div className="oc-funnel-bar-wrap">
                <div className="oc-funnel-bar" style={{ width: `${Math.min(100, f.open_rate)}%` }} />
              </div>
              <div className="oc-funnel-nums">{f.sent} sent · {f.opened} opened · {f.clicked} clicked</div>
            </div>
          ))}
        </div>
      )}

      {/* Filters */}
      <div className="oc-filters">
        <select value={stage} onChange={(e) => setStage(e.target.value)} className="oc-select">
          <option value="">All stages</option>
          {STAGES.map((st) => <option key={st} value={st}>{st}</option>)}
        </select>
        <select value={segment} onChange={(e) => setSegment(e.target.value)} className="oc-select">
          <option value="">All segments</option>
          {SEGMENTS.map((sg) => <option key={sg} value={sg}>{sg}</option>)}
        </select>
        <button className="oc-btn" onClick={refreshAll}>Refresh</button>
        <span className="oc-count">{leads.length} lead{leads.length !== 1 ? 's' : ''}</span>
      </div>

      {/* Bulk action bar */}
      {selectedIds.size > 0 && (
        <div className="oc-bulk">
          <span className="oc-bulk-count">{selectedIds.size} selected</span>
          <button className="oc-btn oc-btn-sm" onClick={() => bulkAction('resume')} disabled={busyCampaign}>Resume</button>
          <button className="oc-btn oc-btn-sm" onClick={() => bulkAction('pause')} disabled={busyCampaign}>Pause</button>
          <button className="oc-btn oc-btn-sm oc-btn-danger" onClick={() => bulkAction('stop')} disabled={busyCampaign}>Stop</button>
          <label className="oc-bulk-stage">
            Set stage
            <select className="oc-select oc-select-sm" defaultValue="" disabled={busyCampaign}
                    onChange={(e) => { if (e.target.value) { bulkAction('stage', { stage: e.target.value }); e.target.value = ''; } }}>
              <option value="">—</option>
              {STAGES.map((st) => <option key={st} value={st}>{st}</option>)}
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
              <th>Name</th><th>Email</th><th>Firm</th><th>Segment</th>
              <th>Stage</th><th>Drip</th><th className="num">Opens</th><th className="num">Clicks</th>
              <th>Last activity</th><th className="actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={11} className="oc-empty">Loading…</td></tr>
            ) : leads.length === 0 ? (
              <tr><td colSpan={11} className="oc-empty">No leads yet. Use “Import leads” to add your prospect list.</td></tr>
            ) : leads.map((l) => {
              const ds = l.drip_status || 'active';
              return (
                <tr key={l.id} onClick={() => openDetail(l.id)} className={`oc-row ${selectedIds.has(l.id) ? 'is-sel' : ''}`}>
                  <td className="chk" onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={selectedIds.has(l.id)} onChange={() => toggleSelect(l.id)} aria-label={`Select ${l.email}`} />
                  </td>
                  <td className="oc-strong">{l.name || '—'}</td>
                  <td className="oc-mono">{l.email}</td>
                  <td>{l.firm || '—'}</td>
                  <td>{l.segment || '—'}</td>
                  <td><StageBadge stage={l.stage} /></td>
                  <td><DripBadge status={ds} /></td>
                  <td className="num">{l.opens || 0}</td>
                  <td className="num">{l.clicks || 0}</td>
                  <td className="oc-muted">{fmtDate(l.last_activity)}</td>
                  <td className="actions" onClick={(e) => e.stopPropagation()}>
                    <div className="oc-rowacts">
                      {ds === 'active'
                        ? <button className="oc-ibtn" title="Pause drip" onClick={() => setDrip(l.id, 'paused')}>Pause</button>
                        : ds === 'paused'
                          ? <button className="oc-ibtn" title="Resume drip" onClick={() => setDrip(l.id, 'active')}>Resume</button>
                          : <button className="oc-ibtn" title="Reactivate drip" onClick={() => setDrip(l.id, 'active')}>Reactivate</button>}
                      {ds !== 'stopped' && <button className="oc-ibtn danger" title="Stop drip" onClick={() => setDrip(l.id, 'stopped')}>Stop</button>}
                      <button className="oc-ibtn accent" title="Send next email now" onClick={() => sendNext(l.id)}>Send next</button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Detail drawer */}
      {selected && (
        <>
          <div className="oc-drawer-scrim" onClick={() => setSelected(null)} />
          <aside className="oc-drawer">
            {detailLoading || !selected.lead?.email ? (
              <div className="oc-empty" style={{ padding: 40 }}>Loading lead…</div>
            ) : (
              <LeadDetail
                payload={selected}
                notesDraft={notesDraft}
                setNotesDraft={setNotesDraft}
                onClose={() => setSelected(null)}
                onPatch={patchLead}
                onSetDrip={setDrip}
                onSendNext={sendNext}
              />
            )}
          </aside>
        </>
      )}

      {/* Import modal */}
      {importOpen && (
        <>
          <div className="oc-drawer-scrim" onClick={() => !importBusy && setImportOpen(false)} />
          <div className="oc-modal">
            <div className="oc-modal-head">
              <h3>Import leads</h3>
              <button className="oc-x" onClick={() => !importBusy && setImportOpen(false)}>×</button>
            </div>
            <p className="oc-hint">
              Paste CSV with a header row (<code>email,name,firm,phone,segment,source</code>) or a JSON array of
              lead objects. Existing emails are skipped. New leads start at stage <b>new</b>, drip <b>active</b>;
              nothing sends until the engine is enabled and the campaign is started.
            </p>
            <textarea
              className="oc-textarea"
              placeholder={'email,name,firm,segment\nasha@example.com,Asha Mehta,Mehta & Co,solo'}
              value={importText}
              onChange={(e) => setImportText(e.target.value)}
              rows={10}
            />
            {importResult && (
              <div className={`oc-import-result ${importResult.error ? 'err' : ''}`}>
                {importResult.error
                  ? `Error: ${importResult.message}`
                  : `Added ${importResult.added_count}, skipped ${importResult.skipped_count}${importResult.errors?.length ? `, ${importResult.errors.length} invalid` : ''}.`}
              </div>
            )}
            <div className="oc-modal-foot">
              <button className="oc-btn" onClick={() => setImportOpen(false)} disabled={importBusy}>Close</button>
              <button className="oc-btn oc-btn-primary" onClick={submitImport} disabled={importBusy || !importText.trim()}>
                {importBusy ? 'Importing…' : 'Import'}
              </button>
            </div>
          </div>
        </>
      )}

      {/* Flash toast */}
      {flash && (
        <div className={`oc-flash ${flash.ok ? 'ok' : 'err'}`} onClick={() => setFlash(null)}>
          {flash.message}
        </div>
      )}
    </div>
  );
}

function LeadDetail({ payload, notesDraft, setNotesDraft, onClose, onPatch, onSetDrip, onSendNext }) {
  const { lead, sends = [], timeline = [] } = payload;
  const [busy, setBusy] = useState(false);
  const [savedNote, setSavedNote] = useState(false);
  const ds = lead.drip_status || 'active';

  const changeStage = async (e) => {
    setBusy(true);
    try { await onPatch(lead.id, { stage: e.target.value }); } finally { setBusy(false); }
  };
  const markReplied = async () => {
    setBusy(true);
    try { await onPatch(lead.id, { mark_replied: true }); } finally { setBusy(false); }
  };
  const saveNotes = async () => {
    setBusy(true); setSavedNote(false);
    try { await onPatch(lead.id, { notes: notesDraft }); setSavedNote(true); } finally { setBusy(false); }
  };

  return (
    <div className="oc-detail">
      <div className="oc-detail-head">
        <div>
          <div className="oc-detail-name">{lead.name || lead.email}</div>
          <div className="oc-mono oc-muted">{lead.email}</div>
        </div>
        <button className="oc-x" onClick={onClose}>×</button>
      </div>

      <div className="oc-detail-badges">
        <StageBadge stage={lead.stage} />
        <DripBadge status={ds} />
      </div>

      {/* Per-lead drip control */}
      <div className="oc-drip-ctl">
        {ds === 'active'
          ? <button className="oc-btn oc-btn-sm" onClick={() => onSetDrip(lead.id, 'paused')} disabled={busy}>Pause drip</button>
          : <button className="oc-btn oc-btn-sm" onClick={() => onSetDrip(lead.id, 'active')} disabled={busy}>{ds === 'stopped' ? 'Reactivate drip' : 'Resume drip'}</button>}
        {ds !== 'stopped' && <button className="oc-btn oc-btn-sm oc-btn-danger" onClick={() => onSetDrip(lead.id, 'stopped')} disabled={busy}>Stop drip</button>}
        <button className="oc-btn oc-btn-sm oc-btn-primary" onClick={() => onSendNext(lead.id)} disabled={busy}>Send next now</button>
      </div>

      <div className="oc-detail-meta">
        {lead.firm && <div><span>Firm</span>{lead.firm}</div>}
        {lead.phone && <div><span>Phone</span>{lead.phone}</div>}
        {lead.segment && <div><span>Segment</span>{lead.segment}</div>}
        {lead.source && <div><span>Source</span>{lead.source}</div>}
        <div><span>Added</span>{fmtDate(lead.created_at)}</div>
        {lead.replied_from_seq != null && <div><span>Replied from</span>Email #{lead.replied_from_seq}</div>}
      </div>

      <div className="oc-detail-actions">
        <label className="oc-field">
          <span>Stage</span>
          <select value={lead.stage} onChange={changeStage} disabled={busy} className="oc-select">
            {STAGES.map((st) => <option key={st} value={st}>{st}</option>)}
          </select>
        </label>
        <button className="oc-btn oc-btn-primary" onClick={markReplied} disabled={busy || lead.stage === 'replied'}>
          Mark replied
        </button>
      </div>

      <div className="oc-field">
        <span>Notes</span>
        <textarea className="oc-textarea" rows={3} value={notesDraft} onChange={(e) => { setNotesDraft(e.target.value); setSavedNote(false); }} />
        <button className="oc-btn oc-btn-sm" onClick={saveNotes} disabled={busy}>{savedNote ? 'Saved ✓' : 'Save notes'}</button>
      </div>

      <div className="oc-section-title">Sends</div>
      {sends.length === 0 ? <div className="oc-muted oc-small">No emails sent yet.</div> : (
        <ul className="oc-sends">
          {sends.map((sd) => (
            <li key={sd.id}>
              <span className="oc-seq">#{sd.seq_no}</span>
              <span className="oc-send-subj">{sd.subject}</span>
              <span className={`oc-send-status ${sd.status}`}>{sd.status}</span>
              <span className="oc-muted oc-small">{fmtDate(sd.created_at)}</span>
            </li>
          ))}
        </ul>
      )}

      <div className="oc-section-title">Event timeline</div>
      {timeline.length === 0 ? <div className="oc-muted oc-small">No engagement events recorded.</div> : (
        <ul className="oc-timeline">
          {timeline.map((t) => (
            <li key={t.id}>
              <span className={`oc-ev oc-ev-${t.event_type}`}>{t.event_type}</span>
              {t.seq_no != null && <span className="oc-seq">#{t.seq_no}</span>}
              {t.url && <a href={t.url} target="_blank" rel="noreferrer" className="oc-ev-url">{t.url}</a>}
              <span className="oc-muted oc-small">{fmtDate(t.created_at)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const STYLES = `
.oc-root{ padding:28px 32px 60px; max-width:1240px; margin:0 auto; color:#1c2024; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif; background:transparent; }
.oc-root *{ box-sizing:border-box; }
.oc-header{ display:flex; align-items:flex-start; justify-content:space-between; gap:16px; margin-bottom:18px; }
.oc-title{ font-size:24px; font-weight:700; margin:0 0 4px; letter-spacing:-0.3px; }
.oc-subtitle{ font-size:13px; color:#5c6366; margin:0; }

/* Campaign control bar */
.oc-control{ background:#fff; border:1px solid #e6e8ea; border-radius:14px; padding:16px 18px; margin-bottom:18px; }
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
.oc-input:focus{ outline:none; border-color:${ACCENT}; }

.oc-stats{ display:grid; grid-template-columns:repeat(5,1fr); gap:12px; margin-bottom:16px; }
@media(max-width:900px){ .oc-stats{ grid-template-columns:repeat(2,1fr); } }
.oc-stat{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; padding:16px 18px; }
.oc-stat-val{ font-size:26px; font-weight:700; line-height:1.1; letter-spacing:-0.5px; }
.oc-stat-label{ font-size:12px; color:#5c6366; margin-top:4px; font-weight:600; }
.oc-stat-sub{ font-size:11px; color:#9aa0a6; margin-top:2px; }

.oc-funnel{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; padding:14px 18px; margin-bottom:18px; display:flex; flex-direction:column; gap:7px; }
.oc-funnel-step{ display:grid; grid-template-columns:70px 1fr auto; align-items:center; gap:12px; }
.oc-funnel-seq{ font-size:12px; color:#5c6366; font-weight:600; }
.oc-funnel-bar-wrap{ background:#eef1f4; border-radius:6px; height:10px; overflow:hidden; }
.oc-funnel-bar{ background:${ACCENT}; height:100%; border-radius:6px; transition:width .3s ease; min-width:2px; }
.oc-funnel-nums{ font-size:11.5px; color:#9aa0a6; white-space:nowrap; }

.oc-filters{ display:flex; align-items:center; gap:10px; margin-bottom:12px; }
.oc-select{ border:1px solid #d7dadd; border-radius:8px; padding:7px 10px; font-size:13px; background:#fff; color:#1c2024; cursor:pointer; }
.oc-select-sm{ padding:5px 8px; font-size:12.5px; }
.oc-count{ margin-left:auto; font-size:12.5px; color:#9aa0a6; }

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

.oc-table-wrap{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; overflow:hidden; }
.oc-table{ width:100%; border-collapse:collapse; font-size:13px; }
.oc-table th{ text-align:left; padding:11px 12px; color:#8a8f94; font-weight:600; font-size:11.5px; text-transform:uppercase; letter-spacing:.03em; border-bottom:1px solid #eef1f4; background:#fafbfc; white-space:nowrap; }
.oc-table th.num, .oc-table td.num{ text-align:right; }
.oc-table th.chk, .oc-table td.chk{ width:34px; text-align:center; padding-left:12px; padding-right:4px; }
.oc-table th.actions, .oc-table td.actions{ text-align:right; white-space:nowrap; }
.oc-table td{ padding:11px 12px; border-bottom:1px solid #f2f4f6; }
.oc-table input[type=checkbox]{ cursor:pointer; width:15px; height:15px; accent-color:${ACCENT}; }
.oc-row{ cursor:pointer; }
.oc-row:hover{ background:#f7fbf8; }
.oc-row.is-sel{ background:#f3f9f4; }
.oc-table tr:last-child td{ border-bottom:none; }
.oc-strong{ font-weight:600; }
.oc-mono{ font-family:'IBM Plex Mono',ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }
.oc-muted{ color:#9aa0a6; }
.oc-small{ font-size:11.5px; }
.oc-empty{ text-align:center; color:#9aa0a6; padding:40px 20px; font-size:13.5px; }

.oc-rowacts{ display:inline-flex; gap:5px; justify-content:flex-end; }
.oc-ibtn{ border:1px solid #e0e3e6; background:#fff; color:#5c6366; border-radius:6px; padding:4px 8px; font-size:11.5px; font-weight:600; cursor:pointer; transition:all .14s ease; }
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
.oc-detail-badges{ display:flex; gap:8px; margin-bottom:14px; }
.oc-drip-ctl{ display:flex; gap:8px; flex-wrap:wrap; margin-bottom:16px; padding-bottom:16px; border-bottom:1px solid #eef1f4; }
.oc-x{ background:none; border:none; font-size:24px; line-height:1; color:#9aa0a6; cursor:pointer; padding:0 4px; }
.oc-x:hover{ color:#1c2024; }
.oc-detail-meta{ display:grid; grid-template-columns:1fr 1fr; gap:8px 16px; background:#fafbfc; border:1px solid #eef1f4; border-radius:10px; padding:12px 14px; margin-bottom:16px; font-size:13px; }
.oc-detail-meta div span{ display:block; font-size:10.5px; text-transform:uppercase; letter-spacing:.04em; color:#9aa0a6; margin-bottom:1px; }
.oc-detail-actions{ display:flex; align-items:flex-end; gap:12px; margin-bottom:16px; }
.oc-field{ display:flex; flex-direction:column; gap:4px; font-size:12px; font-weight:600; color:#5c6366; }
.oc-field span{ font-size:11px; }
.oc-textarea{ border:1px solid #d7dadd; border-radius:8px; padding:9px 11px; font-size:13px; font-family:inherit; resize:vertical; width:100%; color:#1c2024; }
.oc-textarea:focus, .oc-select:focus{ outline:none; border-color:${ACCENT}; }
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

.oc-restricted{ max-width:520px; margin:12vh auto; text-align:center; }
.oc-restricted h2{ font-size:20px; margin-bottom:8px; }
.oc-restricted p{ color:#5c6366; font-size:14px; line-height:1.55; }

.oc-flash{ position:fixed; right:22px; bottom:22px; z-index:80; max-width:360px; padding:12px 16px; border-radius:10px; font-size:13px; font-weight:500; line-height:1.45; box-shadow:0 10px 34px rgba(0,0,0,.18); cursor:pointer; }
.oc-flash.ok{ background:#eafaef; color:#14702f; border:1px solid #bfe8c6; }
.oc-flash.err{ background:#fdecec; color:#b5302b; border:1px solid #f3c7c5; }
`;
