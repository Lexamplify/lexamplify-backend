import React, { useState, useEffect, useCallback } from 'react';

/**
 * frontend/src/components/admin/OutreachCRM.jsx
 *
 * Founder-only CRM for the outreach email sequence. Shows which leads
 * opened / clicked / replied, lets the founder import leads, edit a lead's
 * funnel stage, mark a reply, and read a per-lead event timeline.
 *
 * Wired to the admin API (all @admin_required on the backend):
 *   GET   /api/admin/marketing/stats
 *   GET   /api/admin/marketing/leads?stage=&segment=
 *   GET   /api/admin/marketing/leads/:id
 *   POST  /api/admin/marketing/leads        (import — JSON array or CSV paste)
 *   PATCH /api/admin/marketing/leads/:id     (stage / notes / mark replied)
 *
 * Design: light background only, single green accent (#34b233), no gradients.
 * Auth cookie + CSRF are attached globally by utils/authFetch.js's fetch
 * patch, so plain fetch() with credentials is all that's needed.
 */

const ACCENT = '#34b233';
const API = import.meta.env.VITE_API_BASE_URL || '';

const STAGES = ['new', 'contacted', 'opened', 'engaged', 'replied', 'booked', 'unsubscribed', 'bounced'];
const SEGMENTS = ['solo', 'firm', 'corporate'];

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

function StageBadge({ stage }) {
  const s = STAGE_STYLE[stage] || STAGE_STYLE.new;
  return (
    <span className="oc-badge" style={{ background: s.bg, color: s.fg }}>
      <span className="oc-dot" style={{ background: s.dot }} />{stage}
    </span>
  );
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
    body: JSON.stringify(body),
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

export default function OutreachCRM() {
  const [stats, setStats] = useState(null);
  const [leads, setLeads] = useState([]);
  const [stage, setStage] = useState('');
  const [segment, setSegment] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [restricted, setRestricted] = useState(false);

  const [selected, setSelected] = useState(null);     // detail payload
  const [detailLoading, setDetailLoading] = useState(false);
  const [notesDraft, setNotesDraft] = useState('');

  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState('');
  const [importResult, setImportResult] = useState(null);
  const [importBusy, setImportBusy] = useState(false);

  const loadStats = useCallback(async () => {
    try { setStats(await apiGet('/api/admin/marketing/stats')); }
    catch (e) { if (e.restricted) setRestricted(true); }
  }, []);

  const loadLeads = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const qs = new URLSearchParams();
      if (stage) qs.set('stage', stage);
      if (segment) qs.set('segment', segment);
      const data = await apiGet(`/api/admin/marketing/leads?${qs.toString()}`);
      setLeads(data.leads || []);
    } catch (e) {
      if (e.restricted) setRestricted(true); else setError(e.message);
    } finally { setLoading(false); }
  }, [stage, segment]);

  useEffect(() => { loadStats(); }, [loadStats]);
  useEffect(() => { loadLeads(); }, [loadLeads]);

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
    // Refresh detail + list + stats to reflect the change.
    setSelected((prev) => prev ? { ...prev, lead: data.lead } : prev);
    setNotesDraft(data.lead?.notes || '');
    loadLeads(); loadStats();
    return data.lead;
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
      loadLeads(); loadStats();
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

  return (
    <div className="oc-root"><style>{STYLES}</style>
      <div className="oc-header">
        <div>
          <h1 className="oc-title">Outreach CRM</h1>
          <p className="oc-subtitle">
            Branded 7-email drip · cadence 0/3/7/14/21/30 days ·
            {' '}<span className={`oc-drip ${stats?.drip_enabled ? 'on' : 'off'}`}>
              {stats?.drip_enabled ? 'Drip ENABLED' : 'Drip paused'}
            </span>
          </p>
        </div>
        <button className="oc-btn oc-btn-primary" onClick={() => { setImportOpen(true); setImportResult(null); setImportText(''); }}>
          Import leads
        </button>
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
          {STAGES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={segment} onChange={(e) => setSegment(e.target.value)} className="oc-select">
          <option value="">All segments</option>
          {SEGMENTS.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <button className="oc-btn" onClick={() => { loadLeads(); loadStats(); }}>Refresh</button>
        <span className="oc-count">{leads.length} lead{leads.length !== 1 ? 's' : ''}</span>
      </div>

      {error && <div className="oc-error">{error}</div>}

      {/* Leads table */}
      <div className="oc-table-wrap">
        <table className="oc-table">
          <thead>
            <tr>
              <th>Name</th><th>Email</th><th>Firm</th><th>Segment</th>
              <th>Stage</th><th className="num">Opens</th><th className="num">Clicks</th>
              <th>Last activity</th><th className="num">Replied&nbsp;#</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={9} className="oc-empty">Loading…</td></tr>
            ) : leads.length === 0 ? (
              <tr><td colSpan={9} className="oc-empty">No leads yet. Use “Import leads” to add your prospect list.</td></tr>
            ) : leads.map((l) => (
              <tr key={l.id} onClick={() => openDetail(l.id)} className="oc-row">
                <td className="oc-strong">{l.name || '—'}</td>
                <td className="oc-mono">{l.email}</td>
                <td>{l.firm || '—'}</td>
                <td>{l.segment || '—'}</td>
                <td><StageBadge stage={l.stage} /></td>
                <td className="num">{l.opens || 0}</td>
                <td className="num">{l.clicks || 0}</td>
                <td className="oc-muted">{fmtDate(l.last_activity)}</td>
                <td className="num">{l.replied_from_seq != null ? `#${l.replied_from_seq}` : '—'}</td>
              </tr>
            ))}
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
              lead objects. Existing emails are skipped. New leads start at stage <b>new</b>; nothing sends until
              the drip is enabled.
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
    </div>
  );
}

function LeadDetail({ payload, notesDraft, setNotesDraft, onClose, onPatch }) {
  const { lead, sends = [], timeline = [] } = payload;
  const [busy, setBusy] = useState(false);
  const [savedNote, setSavedNote] = useState(false);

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
            {STAGES.map((s) => <option key={s} value={s}>{s}</option>)}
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
          {sends.map((s) => (
            <li key={s.id}>
              <span className="oc-seq">#{s.seq_no}</span>
              <span className="oc-send-subj">{s.subject}</span>
              <span className={`oc-send-status ${s.status}`}>{s.status}</span>
              <span className="oc-muted oc-small">{fmtDate(s.created_at)}</span>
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
.oc-root{ padding:28px 32px 60px; max-width:1200px; margin:0 auto; color:#1c2024; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif; background:transparent; }
.oc-root *{ box-sizing:border-box; }
.oc-header{ display:flex; align-items:flex-start; justify-content:space-between; gap:16px; margin-bottom:20px; }
.oc-title{ font-size:24px; font-weight:700; margin:0 0 4px; letter-spacing:-0.3px; }
.oc-subtitle{ font-size:13px; color:#5c6366; margin:0; }
.oc-drip{ font-weight:600; padding:1px 8px; border-radius:20px; font-size:11.5px; }
.oc-drip.on{ background:#eafaef; color:#1f8a3b; }
.oc-drip.off{ background:#f1f1f2; color:#8a8f94; }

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
.oc-count{ margin-left:auto; font-size:12.5px; color:#9aa0a6; }

.oc-btn{ border:1px solid #d7dadd; background:#fff; color:#1c2024; border-radius:8px; padding:7px 14px; font-size:13px; font-weight:600; cursor:pointer; transition:border-color .15s ease,background .15s ease; }
.oc-btn:hover:not(:disabled){ border-color:${ACCENT}; color:${ACCENT}; }
.oc-btn:disabled{ opacity:.5; cursor:not-allowed; }
.oc-btn-primary{ background:${ACCENT}; border-color:${ACCENT}; color:#fff; }
.oc-btn-primary:hover:not(:disabled){ background:#2c9a2b; border-color:#2c9a2b; color:#fff; }
.oc-btn-sm{ padding:5px 10px; font-size:12px; margin-top:6px; align-self:flex-start; }

.oc-error{ background:#fdecec; color:#b5302b; border:1px solid #f3c7c5; border-radius:8px; padding:10px 14px; font-size:13px; margin-bottom:12px; }

.oc-table-wrap{ background:#fff; border:1px solid #e6e8ea; border-radius:12px; overflow:hidden; }
.oc-table{ width:100%; border-collapse:collapse; font-size:13px; }
.oc-table th{ text-align:left; padding:11px 14px; color:#8a8f94; font-weight:600; font-size:11.5px; text-transform:uppercase; letter-spacing:.03em; border-bottom:1px solid #eef1f4; background:#fafbfc; }
.oc-table th.num, .oc-table td.num{ text-align:right; }
.oc-table td{ padding:12px 14px; border-bottom:1px solid #f2f4f6; }
.oc-row{ cursor:pointer; }
.oc-row:hover{ background:#f7fbf8; }
.oc-table tr:last-child td{ border-bottom:none; }
.oc-strong{ font-weight:600; }
.oc-mono{ font-family:'IBM Plex Mono',ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }
.oc-muted{ color:#9aa0a6; }
.oc-small{ font-size:11.5px; }
.oc-empty{ text-align:center; color:#9aa0a6; padding:40px 20px; font-size:13.5px; }

.oc-badge{ display:inline-flex; align-items:center; gap:6px; padding:3px 9px; border-radius:20px; font-size:11.5px; font-weight:600; text-transform:capitalize; }
.oc-dot{ width:6px; height:6px; border-radius:50%; }

.oc-drawer-scrim{ position:fixed; inset:0; background:rgba(20,24,28,.28); z-index:60; }
.oc-drawer{ position:fixed; top:0; right:0; bottom:0; width:min(480px,94vw); background:#fff; border-left:1px solid #e6e8ea; box-shadow:-10px 0 40px rgba(0,0,0,.12); z-index:61; overflow-y:auto; }
.oc-detail{ padding:22px 24px 40px; }
.oc-detail-head{ display:flex; align-items:flex-start; justify-content:space-between; margin-bottom:16px; }
.oc-detail-name{ font-size:18px; font-weight:700; }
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
.oc-hint code, .oc-restricted code{ background:#eef1f4; padding:1px 5px; border-radius:5px; font-size:11.5px; }
.oc-modal-foot{ display:flex; justify-content:flex-end; gap:10px; margin-top:14px; }
.oc-import-result{ margin-top:10px; font-size:13px; background:#eafaef; color:#1f8a3b; border:1px solid #cdeccf; border-radius:8px; padding:9px 12px; }
.oc-import-result.err{ background:#fdecec; color:#b5302b; border-color:#f3c7c5; }

.oc-restricted{ max-width:520px; margin:12vh auto; text-align:center; }
.oc-restricted h2{ font-size:20px; margin-bottom:8px; }
.oc-restricted p{ color:#5c6366; font-size:14px; line-height:1.55; }
`;
