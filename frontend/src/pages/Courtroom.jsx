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
  const tone = s === 'unanswered' ? 'lx-badge--risk' : '';
  return (
    <li className="lx-item">
      <div className="lx-item__body">
        <div className="lx-item__title">{issue.idx}. {issue.label}</div>
        <div className="lx-item__meta">
          <span className={`lx-badge ${tone}`}>{STATUS_TEXT[s] || s}</span>
        </div>
      </div>
    </li>
  );
}

function Turn({ turn, onReplay }) {
  const who = ROLE_LABEL[turn.role] || turn.role;
  const isYou = turn.role === 'advocate';
  const isCourt = turn.role === 'bench';
  return (
    <div
      className="lx-card lx-card--pad"
      style={{
        marginBottom: 10,
        borderLeft: `3px solid ${isCourt ? 'var(--accent-primary)' : isYou ? 'var(--accent-success)' : 'var(--border, #ddd)'}`,
      }}
    >
      <div className="lx-between" style={{ alignItems: 'baseline', marginBottom: 6 }}>
        <strong style={{ fontSize: 13 }}>{who}</strong>
        <span className="lx-muted" style={{ fontSize: 12 }}>
          {turn.phase}
          {turn.simulated === false && ' · produced without AI'}
        </span>
      </div>
      <p style={{ margin: 0, whiteSpace: 'pre-wrap', lineHeight: 1.6 }}>{turn.text}</p>
      {turn.expects_answer && (
        <p className="lx-muted" style={{ margin: '8px 0 0', fontSize: 12 }}>
          The court is waiting for an answer to this.
        </p>
      )}
      {Array.isArray(turn.cites) && turn.cites.length > 0 && (
        <p className="lx-muted" style={{ margin: '8px 0 0', fontSize: 12 }}>
          Authorities offered here: {turn.cites.join('; ')}
        </p>
      )}
      {onReplay && (
        <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm" style={{ marginTop: 8 }}
                onClick={() => onReplay(turn.seq)}>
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
      setState(await api('/hearings', {
        method: 'POST',
        body: JSON.stringify({ document_text: brief, difficulty }),
      }));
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
        body: JSON.stringify({ text, issue_id: upNext?.issue_id || null }),
      });
      setState(next);
      setDraft('');
      setNote(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setSpeaking(false);
    }
  };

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
      <div className="lx-page lx-rise">
        <div className="lx-between ph">
          <div>
            <div className="ph__eyebrow">Litigation</div>
            <h1 className="ph__title">Virtual Courtroom</h1>
            <p className="ph__sub">
              Rehearse the hearing. You argue; the bench interrupts, presses the point you
              have not answered, and delivers an order. Everything said is on the record.
            </p>
          </div>
        </div>

        <div className="lx-card lx-card--pad lx-mt-l">
          <div className="lx-stack">
            <label className="lbl" htmlFor="cr-brief">The brief, or the material facts</label>
            <textarea
              id="cr-brief" className="inp" rows={12} value={brief}
              onChange={(e) => setBrief(e.target.value)}
              placeholder="Paste the plaint, the written statement, or a note of the facts and the relief sought. The court reads this once, and the facts are then fixed for the hearing."
            />
          </div>

          <div className="lx-stack lx-mt-l">
            <span className="lbl">The bench</span>
            <div className="lx-row" style={{ gap: 8, flexWrap: 'wrap' }}>
              {DIFFICULTY.map((d) => (
                <button
                  key={d.id} type="button"
                  className={`lx-btn lx-btn--sm ${difficulty === d.id ? 'lx-btn--primary' : 'lx-btn--ghost'}`}
                  onClick={() => setDifficulty(d.id)} title={d.note}
                >
                  {d.label}
                </button>
              ))}
            </div>
            <p className="lx-muted" style={{ fontSize: 12, marginTop: 6 }}>
              {DIFFICULTY.find((d) => d.id === difficulty)?.note}
            </p>
          </div>

          {error && <p className="lx-badge lx-badge--risk lx-mt-l">{error}</p>}

          <div className="lx-mt-l">
            <button type="button" className="lx-btn lx-btn--primary"
                    onClick={openHearing} disabled={!brief.trim() || opening}>
              {opening ? 'The court is reading the brief…' : 'Call on the matter'}
            </button>
          </div>
        </div>

        {hearings.length > 0 && (
          <div className="lx-mt-l">
            <div className="lx-section-head">Earlier hearings</div>
            <ul className="lx-list">
              {hearings.map((h) => (
                <li key={h.id} className="lx-item">
                  <div className="lx-item__body">
                    <div className="lx-item__title">{h.title || 'Untitled matter'}</div>
                    <div className="lx-item__meta">
                      <span className="lx-muted">
                        {h.phase === 'closed' ? 'concluded' : `at ${h.phase}`}
                        {h.parent_hearing_id && ' · a replay'}
                      </span>
                    </div>
                  </div>
                  <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm"
                          onClick={() => resume(h.id)}>Open</button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  }

  // ── The hearing ─────────────────────────────────────────────────────────
  const rec = state.case_record || {};
  return (
    <div className="lx-page lx-rise">
      <div className="lx-between ph">
        <div>
          <div className="ph__eyebrow">{rec.forum || 'Virtual Courtroom'}</div>
          <h1 className="ph__title">{state.hearing.title || 'Untitled matter'}</h1>
          <p className="ph__sub">
            {state.hearing.parent_hearing_id
              ? `A replay, resumed from turn ${state.hearing.forked_from_seq}.`
              : rec.matter_type || ''}
          </p>
        </div>
        <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => { setState(null); setAssessment(null); }}>
          Leave the hearing
        </button>
      </div>

      {/* Order of business. A phase shows as reached because the server said so. */}
      <div className="lx-card lx-card--pad lx-mt-l">
        <div className="lx-row" style={{ gap: 6, flexWrap: 'wrap' }}>
          {(state.phases || []).map((p, i) => (
            <span key={p.id} className={`chip ${i === phaseIndex ? 'lx-badge' : ''}`}
                  style={{ opacity: i <= phaseIndex ? 1 : 0.45, fontSize: 12 }}>
              {p.label}
            </span>
          ))}
        </div>
      </div>

      <div className="lx-mt-l" style={{ display: 'grid', gap: 18, gridTemplateColumns: 'minmax(0, 2fr) minmax(240px, 1fr)' }}>
        <div style={{ minWidth: 0 }}>
          <div className="lx-section-head">The record</div>
          {(state.transcript || []).map((t) => (
            <Turn key={t.seq} turn={t} onReplay={t.role === 'advocate' ? replay : null} />
          ))}
          <div ref={transcriptEnd} />

          {error && <p className="lx-badge lx-badge--risk">{error}</p>}

          {note && (
            <div
              className="lx-card lx-card--pad"
              style={{ marginBottom: 10, borderStyle: 'dashed', background: 'var(--paper-2, transparent)' }}
            >
              <div className="lx-between" style={{ alignItems: 'baseline', marginBottom: 8 }}>
                <strong style={{ fontSize: 13 }}>Your junior, leaning over</strong>
                <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => setNote(null)}>
                  Dismiss
                </button>
              </div>
              <p className="lx-muted" style={{ fontSize: 12, marginTop: 0 }}>
                Not on the record. Nothing here can be put to you later.
              </p>
              {note.the_point && (
                <p style={{ margin: '0 0 10px', lineHeight: 1.6 }}><em>{note.the_point}</em></p>
              )}
              {Array.isArray(note.answers) && note.answers.length > 0 && (
                <ol style={{ margin: '0 0 10px', paddingLeft: 18, lineHeight: 1.6 }}>
                  {note.answers.map((a, i) => (
                    <li key={i} style={{ marginBottom: 8 }}>
                      <span>{a.line}</span>
                      {a.basis && (
                        <div className="lx-muted" style={{ fontSize: 12 }}>Rests on: {a.basis}</div>
                      )}
                      <button
                        type="button" className="lx-btn lx-btn--ghost lx-btn--sm" style={{ marginTop: 4 }}
                        onClick={() => setDraft((d) => (d ? `${d} ${a.line}` : a.line))}
                        disabled={!yourTurn}
                      >
                        Use this
                      </button>
                    </li>
                  ))}
                </ol>
              )}
              {note.do_not_concede && (
                <p style={{ margin: '0 0 6px', fontSize: 13 }}>
                  <strong>Do not concede:</strong> {note.do_not_concede}
                </p>
              )}
              {note.if_pressed && (
                <p className="lx-muted" style={{ margin: 0, fontSize: 13 }}>
                  If the court will not let it go: {note.if_pressed}
                </p>
              )}
            </div>
          )}

          {!closed && (
            <div className="lx-card lx-card--pad">
              <p className="lx-muted" style={{ marginTop: 0, fontSize: 13 }}>
                {upNext?.reason || 'The court is considering.'}
              </p>
              <textarea
                className="inp" rows={4} value={draft} disabled={!yourTurn || speaking}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={yourTurn ? 'Address the court.' : 'Wait - the court has not called on you.'}
              />
              <div className="lx-between lx-mt-l" style={{ alignItems: 'center' }}>
                <span className="lx-muted" style={{ fontSize: 12 }}>
                  Anything you say here is on the record and can be put to you later.
                </span>
                <div className="lx-row" style={{ gap: 8 }}>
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
            <div className="lx-card lx-card--pad">
              <strong>The hearing has concluded.</strong>
              <div className="lx-row lx-mt-l" style={{ gap: 8 }}>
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
            <div className="lx-card lx-card--pad lx-mt-l">
              <div className="lx-section-head">How it went</div>
              <p className="lx-muted" style={{ fontSize: 13 }}>
                {assessment.questions_from_the_bench} question(s) from the bench
                across {assessment.turns} turns. {assessment.unanswered} left unanswered,
                {' '}{assessment.conceded} conceded.
                {assessment.authorities_unverified > 0
                  && ` ${assessment.authorities_unverified} of ${assessment.authorities_offered} authorities were not verified.`}
              </p>
              <ul className="lx-list">
                {(assessment.issues || []).map((i) => (
                  <li key={i.idx} className="lx-item">
                    <div className="lx-item__body">
                      <div className="lx-item__title">{i.idx}. {i.label}</div>
                      <div className="lx-item__meta">
                        <span className={`lx-badge ${i.left_unanswered ? 'lx-badge--risk' : ''}`}>
                          {STATUS_TEXT[i.status] || i.status}
                        </span>
                        <span className="lx-muted" style={{ marginLeft: 8 }}>
                          {i.questions_put} put, {i.answers_given} answered
                        </span>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <aside style={{ minWidth: 0 }}>
          <div className="lx-section-head">Issues</div>
          <ul className="lx-list">
            {(state.issues || []).map((i) => <Issue key={i.id} issue={i} />)}
          </ul>

          {rec.facts && (
            <>
              <div className="lx-section-head lx-mt-l">The facts, as read</div>
              <p className="lx-muted" style={{ fontSize: 12.5, lineHeight: 1.6 }}>{rec.facts}</p>
            </>
          )}

          {(state.authorities || []).length > 0 && (
            <>
              <div className="lx-section-head lx-mt-l">Authorities on the record</div>
              <ul className="lx-list">
                {state.authorities.map((a) => (
                  <li key={a.id} className="lx-item">
                    <div className="lx-item__body">
                      <div className="lx-item__title" style={{ fontSize: 13 }}>{a.citation}</div>
                      <div className="lx-item__meta">
                        <span className="lx-muted">
                          offered by {ROLE_LABEL[a.offered_by] || a.offered_by}
                          {a.verify_state === 'unchecked' && ' · not verified'}
                        </span>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
