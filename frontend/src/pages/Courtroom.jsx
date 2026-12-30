import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

function csrf() {
  const m = document.cookie.match(/(?:^|;\s*)csrf_access_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}

async function api(path, init = {}) {
  const res = await fetch(`${API_BASE}/api/courtroom${path}`, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-TOKEN': csrf(), ...(init.headers || {}) },
    ...init,
  });
  let body = {};
  try { body = await res.json(); } catch { body = {}; }
  if (!res.ok) {
    const err = new Error(body.message || `The court did not respond (${res.status}).`);
    err.code = body.code;
    err.status = res.status;
    throw err;
  }
  return body;
}

// The page carries its own stylesheet so the transcript can be laid out
// properly: inline styles cannot express a breakpoint, and the first cut
// shipped a fixed two-column grid that strangled the record to four words a
// line on a narrow window.
const CR_STYLES = `
  .cr { --cr-measure: 64ch; }

  /* ── Masthead ─────────────────────────────────────────────────────── */
  .cr-head { border-bottom: 1px solid var(--rule); padding-bottom: 18px; margin-bottom: 22px; }
  .cr-eyebrow {
    font-size: 11px; letter-spacing: .14em; text-transform: uppercase;
    color: var(--accent-ink); font-weight: 600; margin-bottom: 8px;
  }
  .cr-title {
    font-family: var(--font-serif); font-size: clamp(25px, 4.2vw, 38px);
    line-height: 1.15; margin: 0; color: var(--ink); font-weight: 600;
  }
  .cr-sub { color: var(--muted); font-size: 14px; margin: 8px 0 0; max-width: var(--cr-measure); }

  /* ── Order of business ────────────────────────────────────────────── */
  .cr-phases { display: flex; flex-wrap: wrap; gap: 4px 20px; margin-bottom: 26px; }
  .cr-phase {
    display: flex; align-items: center; gap: 7px; font-size: 12px;
    color: var(--muted-2); white-space: nowrap; padding: 4px 0;
  }
  .cr-phase i {
    width: 7px; height: 7px; border-radius: 50%; flex: none;
    border: 1.5px solid var(--muted-2); background: transparent;
  }
  .cr-phase.done { color: var(--ink-soft); }
  .cr-phase.done i { background: var(--accent); border-color: var(--accent); }
  .cr-phase.now { color: var(--ink); font-weight: 600; }
  .cr-phase.now i {
    border-color: var(--accent); background: var(--accent);
    box-shadow: 0 0 0 4px var(--accent-muted);
  }

  /* ── Two columns, until there is no room for two ──────────────────── */
  .cr-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 30px; }
  @media (min-width: 1060px) {
    .cr-grid { grid-template-columns: minmax(0, 1fr) 290px; gap: 44px; align-items: start; }
    .cr-aside { position: sticky; top: 18px; }
  }

  /* ── The record ───────────────────────────────────────────────────── */
  .cr-rule {
    font-size: 11px; letter-spacing: .14em; text-transform: uppercase;
    color: var(--muted); font-weight: 600; margin: 0 0 14px;
  }
  .cr-turn { padding: 0 0 22px 18px; border-left: 2px solid var(--rule); position: relative; }
  .cr-turn + .cr-turn { padding-top: 4px; }
  .cr-turn--court { border-left-color: var(--accent); }
  .cr-turn--you   { border-left-color: var(--accent-success); }
  .cr-who {
    font-size: 11px; letter-spacing: .12em; text-transform: uppercase;
    font-weight: 600; color: var(--ink-soft); margin-bottom: 7px;
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px;
  }
  .cr-turn--court .cr-who { color: var(--accent-ink); }
  .cr-when { font-weight: 400; letter-spacing: .06em; color: var(--muted-2); }
  .cr-said {
    font-family: var(--font-serif); font-size: 16.5px; line-height: 1.75;
    color: var(--ink); margin: 0; max-width: var(--cr-measure);
    white-space: pre-wrap; overflow-wrap: anywhere;
  }
  .cr-aside-note {
    font-size: 12.5px; color: var(--muted); margin: 10px 0 0;
    max-width: var(--cr-measure); line-height: 1.6;
  }
  .cr-waiting { color: var(--accent-ink); font-style: italic; }
  .cr-mini {
    background: none; border: 0; padding: 0; margin-top: 10px; cursor: pointer;
    font: inherit; font-size: 12px; color: var(--muted);
    border-bottom: 1px solid var(--rule);
  }
  .cr-mini:hover { color: var(--accent-ink); border-bottom-color: var(--accent); }

  /* ── The junior's note: visibly not part of the record ────────────── */
  .cr-note {
    border: 1px dashed var(--accent); border-radius: 12px; padding: 18px 20px;
    background: var(--accent-muted); margin: 6px 0 24px; max-width: var(--cr-measure);
  }
  .cr-note h3 {
    font-family: var(--font-serif); font-size: 16px; margin: 0; color: var(--ink); font-weight: 600;
  }
  .cr-note__off { font-size: 12px; color: var(--accent-ink); margin: 2px 0 14px; }
  .cr-note__point { font-size: 14.5px; line-height: 1.65; color: var(--ink); margin: 0 0 16px; }
  .cr-ans { padding: 0 0 14px; }
  .cr-ans + .cr-ans { border-top: 1px solid rgba(176,141,87,.28); padding-top: 14px; }
  .cr-ans__line { font-family: var(--font-serif); font-size: 15.5px; line-height: 1.65; margin: 0; color: var(--ink); }
  .cr-ans__basis { font-size: 12.5px; color: var(--muted); margin: 6px 0 0; line-height: 1.5; }
  .cr-note__warn { font-size: 13.5px; line-height: 1.6; margin: 4px 0 0; color: var(--ink); }
  .cr-note__warn strong { color: var(--accent-danger); }

  /* ── Composer ─────────────────────────────────────────────────────── */
  .cr-say {
    border: 1px solid var(--rule); border-radius: 12px; padding: 16px 18px;
    background: var(--bg-card); max-width: var(--cr-measure);
  }
  .cr-cue { font-size: 13px; color: var(--accent-ink); margin: 0 0 12px; line-height: 1.5; }
  .cr-say textarea {
    width: 100%; box-sizing: border-box; border: 0; outline: 0; resize: vertical;
    min-height: 92px; background: transparent; color: var(--ink);
    font-family: var(--font-serif); font-size: 16px; line-height: 1.7; padding: 0;
  }
  .cr-say textarea::placeholder { color: var(--muted-2); font-family: var(--font-sans); font-size: 14px; }
  .cr-say textarea:disabled { color: var(--muted-2); }
  .cr-say__foot {
    display: flex; flex-wrap: wrap; gap: 12px; align-items: center;
    justify-content: space-between; margin-top: 14px;
    border-top: 1px solid var(--rule); padding-top: 13px;
  }
  .cr-oath { font-size: 12px; color: var(--muted); margin: 0; }
  .cr-live {
    display: inline-block; width: 6px; height: 6px; border-radius: 50%;
    background: var(--accent); margin-left: 8px; vertical-align: middle;
    animation: cr-pulse 1.3s ease-in-out infinite;
  }
  @keyframes cr-pulse { 0%, 100% { opacity: .25; } 50% { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .cr-live { animation: none; opacity: .7; } }

  /* ── Issues ───────────────────────────────────────────────────────── */
  .cr-issue { padding: 11px 0; border-bottom: 1px solid var(--rule); }
  .cr-issue:last-child { border-bottom: 0; }
  .cr-issue__n { font-size: 12px; color: var(--muted-2); margin-right: 6px; }
  .cr-issue__t { font-size: 13.5px; line-height: 1.5; color: var(--ink); }
  .cr-pill {
    display: inline-block; margin-top: 7px; font-size: 11px; letter-spacing: .05em;
    padding: 2px 9px; border-radius: 999px; border: 1px solid var(--rule); color: var(--muted);
  }
  .cr-pill--risk { color: var(--accent-danger); border-color: var(--accent-danger); }
  .cr-pill--done { color: var(--accent-success); border-color: var(--accent-success); }
  .cr-facts { font-size: 13px; line-height: 1.7; color: var(--ink-soft); margin: 0; }
  .cr-auth { font-size: 12.5px; line-height: 1.5; padding: 9px 0; border-bottom: 1px solid var(--rule); }
  .cr-auth:last-child { border-bottom: 0; }
  .cr-auth em { color: var(--muted); font-style: normal; font-size: 11.5px; }

  /* ── Opening screen ───────────────────────────────────────────────── */
  .cr-open { max-width: 720px; }
  .cr-lbl {
    display: block; font-size: 11px; letter-spacing: .12em; text-transform: uppercase;
    font-weight: 600; color: var(--ink-soft); margin-bottom: 9px;
  }
  .cr-brief {
    width: 100%; box-sizing: border-box; border: 1px solid var(--rule); border-radius: 12px;
    background: var(--bg-card); color: var(--ink); padding: 16px 18px; resize: vertical;
    min-height: 230px; font-family: var(--font-serif); font-size: 15.5px; line-height: 1.7;
  }
  .cr-brief:focus { outline: 0; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-muted); }
  .cr-brief::placeholder { font-family: var(--font-sans); font-size: 14px; color: var(--muted-2); line-height: 1.6; }
  .cr-choice { display: flex; flex-wrap: wrap; gap: 8px; }
  .cr-chip {
    border: 1px solid var(--rule); background: var(--bg-card); color: var(--ink-soft);
    border-radius: 999px; padding: 7px 15px; font: inherit; font-size: 13px; cursor: pointer;
    transition: border-color .15s, color .15s, background .15s;
  }
  .cr-chip:hover { border-color: var(--accent); color: var(--ink); }
  .cr-chip[aria-pressed="true"] { border-color: var(--accent); background: var(--accent-muted); color: var(--accent-ink); font-weight: 600; }
  .cr-hint { font-size: 12.5px; color: var(--muted); margin: 9px 0 0; }
  .cr-err {
    font-size: 13.5px; color: var(--accent-danger); border-left: 2px solid var(--accent-danger);
    padding: 8px 0 8px 14px; margin: 18px 0; max-width: var(--cr-measure); line-height: 1.6;
  }
  .cr-past { padding: 13px 0; border-bottom: 1px solid var(--rule); display: flex; gap: 14px; align-items: baseline; justify-content: space-between; }
  .cr-past__t { font-size: 14px; color: var(--ink); }
  .cr-past__m { font-size: 12px; color: var(--muted); margin-top: 3px; }
`;

const ROLE_LABEL = {
  advocate: 'You, for the appellant',
  bench: 'The court',
  opposing: 'Counsel for the respondent',
  clerk: 'Court master',
};

// The ledger states, in the words an advocate would use for them.
const STATUS_TEXT = {
  open: 'not yet argued',
  argued: 'argued',
  pressed: 'the bench has pressed it',
  unanswered: 'unanswered',
  conceded: 'conceded on the record',
  ruled: 'ruled on',
};

const DIFFICULTY = [
  { id: 'patient', label: 'Patient', note: 'Interrupts once a phase.' },
  { id: 'standard', label: 'Has read the file', note: 'Interrupts twice a phase.' },
  { id: 'hot', label: 'Hot bench', note: 'Interrupts up to four times a phase, and presses.' },
];

function Issue({ issue }) {
  const s = issue.status;
  const tone = s === 'unanswered' ? ' cr-pill--risk'
    : (s === 'ruled' || s === 'conceded') ? ' cr-pill--done' : '';
  return (
    <div className="cr-issue">
      <div className="cr-issue__t">
        <span className="cr-issue__n">{issue.idx}.</span>{issue.label}
      </div>
      <span className={`cr-pill${tone}`}>{STATUS_TEXT[s] || s}</span>
    </div>
  );
}

function Turn({ turn, onReplay }) {
  const court = turn.role === 'bench';
  const you = turn.role === 'advocate';
  return (
    <div className={`cr-turn${court ? ' cr-turn--court' : you ? ' cr-turn--you' : ''}`}>
      <div className="cr-who">
        <span>{ROLE_LABEL[turn.role] || turn.role}</span>
        <span className="cr-when">
          {turn.phase}{turn.simulated === false && ' · without AI'}
        </span>
      </div>
      <p className="cr-said">{turn.text}</p>
      {turn.expects_answer && (
        <p className="cr-aside-note cr-waiting">The court is waiting for an answer to this.</p>
      )}
      {Array.isArray(turn.cites) && turn.cites.length > 0 && (
        <p className="cr-aside-note">Authorities offered: {turn.cites.join('; ')}</p>
      )}
      {onReplay && (
        <button type="button" className="cr-mini" onClick={() => onReplay(turn.seq)}>
          Argue again from here
        </button>
      )}
    </div>
  );
}

export default function Courtroom() {
  const [state, setState] = useState(null);
  const [brief, setBrief] = useState('');
  const [difficulty, setDifficulty] = useState('standard');
  const [opening, setOpening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const [assessment, setAssessment] = useState(null);
  const [note, setNote] = useState(null);
  const [asking, setAsking] = useState(false);
  const [live, setLive] = useState(null);   // what the court is doing right now
  const streamRef = useRef(null);
  const [hearings, setHearings] = useState([]);
  const transcriptEnd = useRef(null);

  useEffect(() => {
    api('/hearings').then((d) => setHearings(d.hearings || [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (transcriptEnd.current) transcriptEnd.current.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [state?.transcript?.length]);

  const upNext = state?.up_next;
  const yourTurn = upNext?.role === 'advocate';
  const closed = state?.hearing?.phase === 'closed';

  const openHearing = async () => {
    if (!brief.trim() || opening) return;
    setOpening(true); setError(''); setAssessment(null);
    try {
      const opened = await api('/hearings', {
        method: 'POST',
        body: JSON.stringify({ document_text: brief, difficulty, defer: 1 }),
      });
      setState(opened);
      runCourt(opened.hearing.id);
    } catch (e) {
      setError(e.code === 'AI_UNAVAILABLE'
        ? 'The court cannot sit right now - the AI service is not responding. Your brief is untouched.'
        : e.message);
    } finally {
      setOpening(false);
    }
  };

  const speak = async () => {
    const text = draft.trim();
    if (!text || speaking || !state) return;
    setSpeaking(true); setError('');
    try {
      const next = await api(`/hearings/${state.hearing.id}/turns`, {
        method: 'POST',
        body: JSON.stringify({ text, issue_id: upNext?.issue_id || null, defer_court: 1 }),
      });
      setState(next);
      setDraft('');
      setNote(null);
      runCourt(state.hearing.id);
    } catch (e) {
      setError(e.message);
    } finally {
      setSpeaking(false);
    }
  };

  // Drive the court's turns over SSE so each one lands as it is spoken.
  // Falls back to a plain refetch if the stream cannot be opened, so the
  // hearing is never stuck behind a transport problem.
  const runCourt = useCallback((hearingId) => {
    if (streamRef.current) { streamRef.current.close(); streamRef.current = null; }
    let sawAnything = false;
    const es = new EventSource(`${API_BASE}/api/courtroom/hearings/${hearingId}/stream`,
                               { withCredentials: true });
    streamRef.current = es;

    es.onmessage = (ev) => {
      let m;
      try { m = JSON.parse(ev.data); } catch { return; }
      sawAnything = true;
      if (m.type === 'speaking') setLive({ role: m.role, reason: m.reason });
      else if (m.type === 'phase') setLive({ reason: m.label });
      else if (m.type === 'turn') {
        setState((prev) => prev && { ...prev, transcript: [...(prev.transcript || []), m.turn] });
      } else if (m.type === 'your_turn') {
        setLive(null);
        setState((prev) => prev && { ...prev, up_next: { role: 'advocate', reason: m.reason, issue_id: m.issue_id } });
      } else if (m.type === 'error') {
        setLive(null);
        setError(m.code === 'AI_UNAVAILABLE'
          ? 'The court cannot continue — the AI service is not responding. The record is intact.'
          : 'The court stopped mid-exchange. The record is intact; try again.');
      } else if (m.type === 'done') {
        es.close(); streamRef.current = null; setLive(null);
        // Re-read once at the end so the ledger and authorities are exact.
        api(`/hearings/${hearingId}`).then(setState).catch(() => {});
      }
    };

    es.onerror = () => {
      es.close(); streamRef.current = null; setLive(null);
      if (!sawAnything) api(`/hearings/${hearingId}`).then(setState).catch(() => {});
    };
  }, []);

  useEffect(() => () => { if (streamRef.current) streamRef.current.close(); }, []);

  const askJunior = async () => {
    if (!state || asking) return;
    setAsking(true); setError('');
    try {
      setNote(await api(`/hearings/${state.hearing.id}/counsel`, { method: 'POST' }));
    } catch (e) {
      setError(e.code === 'AI_UNAVAILABLE'
        ? 'Your junior cannot answer right now - the AI service is not responding. The hearing is untouched.'
        : e.message);
    } finally { setAsking(false); }
  };

  const replay = async (fromSeq) => {
    if (!state) return;
    setError('');
    try {
      setState(await api(`/hearings/${state.hearing.id}/replay`, {
        method: 'POST', body: JSON.stringify({ from_seq: fromSeq }),
      }));
      setAssessment(null);
    } catch (e) { setError(e.message); }
  };

  const loadAssessment = async () => {
    if (!state) return;
    try { setAssessment(await api(`/hearings/${state.hearing.id}/assessment`)); }
    catch (e) { setError(e.message); }
  };

  const resume = async (id) => {
    setError(''); setAssessment(null);
    try { setState(await api(`/hearings/${id}`)); } catch (e) { setError(e.message); }
  };

  const phaseIndex = useMemo(() => {
    if (!state) return -1;
    return (state.phases || []).findIndex((p) => p.id === state.hearing.phase);
  }, [state]);

  // ── Opening screen ──────────────────────────────────────────────────────
  if (!state) {
    return (
      <div className="lx-page lx-rise cr">
        <style>{CR_STYLES}</style>
        <div className="cr-open">
          <div className="cr-head">
            <div className="cr-eyebrow">Litigation</div>
            <h1 className="cr-title">Virtual Courtroom</h1>
            <p className="cr-sub">
              Rehearse the hearing. You argue; the bench interrupts, presses the point you
              have not answered, and delivers an order. Everything said is on the record.
            </p>
          </div>

          <label className="cr-lbl" htmlFor="cr-brief">The brief, or the material facts</label>
          <textarea
            id="cr-brief" className="cr-brief" value={brief}
            onChange={(e) => setBrief(e.target.value)}
            placeholder="Paste the plaint, the written statement, or a note of the facts and the relief sought. The court reads this once, and the facts are then fixed for the hearing."
          />

          <div style={{ marginTop: 26 }}>
            <span className="cr-lbl">The bench</span>
            <div className="cr-choice">
              {DIFFICULTY.map((d) => (
                <button
                  key={d.id} type="button" className="cr-chip"
                  aria-pressed={difficulty === d.id} onClick={() => setDifficulty(d.id)}
                >
                  {d.label}
                </button>
              ))}
            </div>
            <p className="cr-hint">{DIFFICULTY.find((d) => d.id === difficulty)?.note}</p>
          </div>

          {error && <p className="cr-err">{error}</p>}

          <div style={{ marginTop: 26 }}>
            <button type="button" className="lx-btn lx-btn--primary"
                    onClick={openHearing} disabled={!brief.trim() || opening}>
              {opening ? 'The court is reading the brief…' : 'Call on the matter'}
            </button>
          </div>

          {hearings.length > 0 && (
            <div style={{ marginTop: 44 }}>
              <p className="cr-rule">Earlier hearings</p>
              {hearings.map((h) => (
                <div key={h.id} className="cr-past">
                  <div>
                    <div className="cr-past__t">{h.title || 'Untitled matter'}</div>
                    <div className="cr-past__m">
                      {h.phase === 'closed' ? 'concluded' : `at ${h.phase}`}
                      {h.parent_hearing_id && ' · a replay'}
                    </div>
                  </div>
                  <button type="button" className="cr-mini" onClick={() => resume(h.id)}>Open</button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  // ── The hearing ─────────────────────────────────────────────────────────
  const rec = state.case_record || {};
  return (
    <div className="lx-page lx-rise cr">
      <style>{CR_STYLES}</style>

      <div className="cr-head">
        <div style={{ display: 'flex', gap: 20, alignItems: 'flex-start', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <div style={{ minWidth: 0 }}>
            <div className="cr-eyebrow">{rec.forum || 'Virtual Courtroom'}</div>
            <h1 className="cr-title">{state.hearing.title || 'Untitled matter'}</h1>
            <p className="cr-sub">
              {state.hearing.parent_hearing_id
                ? `A replay, resumed from turn ${state.hearing.forked_from_seq}.`
                : rec.matter_type || ''}
            </p>
          </div>
          <button type="button" className="cr-mini"
                  onClick={() => { setState(null); setAssessment(null); setNote(null); }}>
            Leave the hearing
          </button>
        </div>
      </div>

      {/* The order of business. A phase is marked reached because the server
          said so - nothing here runs on a timer. */}
      <div className="cr-phases">
        {(state.phases || []).map((p, i) => (
          <span key={p.id} className={`cr-phase${i < phaseIndex ? ' done' : ''}${i === phaseIndex ? ' now' : ''}`}>
            <i />{p.label}
          </span>
        ))}
      </div>

      <div className="cr-grid">
        <div style={{ minWidth: 0 }}>
          <p className="cr-rule">The record</p>
          {(state.transcript || []).map((t) => (
            <Turn key={t.seq} turn={t} onReplay={t.role === 'advocate' ? replay : null} />
          ))}
          <div ref={transcriptEnd} />

          {error && <p className="cr-err">{error}</p>}

          {note && (
            <div className="cr-note">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12 }}>
                <h3>Your junior, leaning over</h3>
                <button type="button" className="cr-mini" style={{ marginTop: 0 }} onClick={() => setNote(null)}>
                  Dismiss
                </button>
              </div>
              <p className="cr-note__off">Not on the record. Nothing here can be put to you later.</p>

              {note.the_point && <p className="cr-note__point">{note.the_point}</p>}

              {Array.isArray(note.answers) && note.answers.map((a, i) => (
                <div className="cr-ans" key={i}>
                  <p className="cr-ans__line">{a.line}</p>
                  {a.basis && <p className="cr-ans__basis">Rests on: {a.basis}</p>}
                  <button
                    type="button" className="cr-mini" disabled={!yourTurn}
                    onClick={() => setDraft((d) => (d ? `${d} ${a.line}` : a.line))}
                  >
                    Use this
                  </button>
                </div>
              ))}

              {note.do_not_concede && (
                <p className="cr-note__warn"><strong>Do not concede:</strong> {note.do_not_concede}</p>
              )}
              {note.if_pressed && (
                <p className="cr-note__warn" style={{ color: 'var(--muted)' }}>
                  If the court will not let it go: {note.if_pressed}
                </p>
              )}
            </div>
          )}

          {!closed && (
            <div className="cr-say">
              <p className="cr-cue">
                {live
                  ? `${live.reason}${live.role ? '' : ''}`
                  : (upNext?.reason || 'The court is considering.')}
                {live && <span className="cr-live" aria-hidden="true" />}
              </p>
              <textarea
                value={draft} disabled={!yourTurn || speaking}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={yourTurn ? 'Address the court.' : 'Wait — the court has not called on you.'}
              />
              <div className="cr-say__foot">
                <p className="cr-oath">On the record, and can be put to you later.</p>
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm"
                          onClick={askJunior} disabled={asking || !(state.transcript || []).length}>
                    {asking ? 'Asking…' : 'How do I meet this?'}
                  </button>
                  <button type="button" className="lx-btn lx-btn--primary lx-btn--sm"
                          onClick={speak} disabled={!yourTurn || speaking || !draft.trim()}>
                    {speaking ? 'On the record…' : 'Submit to the court'}
                  </button>
                </div>
              </div>
            </div>
          )}

          {closed && (
            <div className="cr-say">
              <p className="cr-cue" style={{ marginBottom: 14 }}>The hearing has concluded.</p>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                <button type="button" className="lx-btn lx-btn--primary lx-btn--sm" onClick={loadAssessment}>
                  How it went
                </button>
                <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => replay(1)}>
                  Argue the whole matter again
                </button>
              </div>
            </div>
          )}

          {assessment && (
            <div style={{ marginTop: 34 }}>
              <p className="cr-rule">How it went</p>
              <p className="cr-facts" style={{ maxWidth: 'var(--cr-measure)', marginBottom: 16 }}>
                {assessment.questions_from_the_bench} question(s) from the bench across{' '}
                {assessment.turns} turns. {assessment.unanswered} left unanswered,{' '}
                {assessment.conceded} conceded.
                {assessment.authorities_unverified > 0
                  && ` ${assessment.authorities_unverified} of ${assessment.authorities_offered} authorities were not verified.`}
              </p>
              {(assessment.issues || []).map((i) => (
                <div key={i.idx} className="cr-issue">
                  <div className="cr-issue__t">
                    <span className="cr-issue__n">{i.idx}.</span>{i.label}
                  </div>
                  <span className={`cr-pill${i.left_unanswered ? ' cr-pill--risk' : ''}`}>
                    {STATUS_TEXT[i.status] || i.status}
                  </span>
                  <span className="cr-pill" style={{ marginLeft: 6 }}>
                    {i.questions_put} put · {i.answers_given} answered
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <aside className="cr-aside">
          <p className="cr-rule">Issues</p>
          {(state.issues || []).map((i) => <Issue key={i.id} issue={i} />)}

          {rec.facts && (
            <>
              <p className="cr-rule" style={{ marginTop: 30 }}>The facts, as read</p>
              <p className="cr-facts">{rec.facts}</p>
            </>
          )}

          {(state.authorities || []).length > 0 && (
            <>
              <p className="cr-rule" style={{ marginTop: 30 }}>Authorities on the record</p>
              {state.authorities.map((a) => (
                <div key={a.id} className="cr-auth">
                  {a.citation}
                  <br />
                  <em>
                    offered by {ROLE_LABEL[a.offered_by] || a.offered_by}
                    {a.verify_state === 'unchecked' && ' · not verified'}
                  </em>
                </div>
              ))}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
