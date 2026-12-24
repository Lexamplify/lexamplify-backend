import { useRef, useState } from 'react';
import { EDITOR_TOOLS, toolByName } from '../../agent/editorTools.js';

// The interactive editor agent: a chat/act panel beside the PDF editor. The user
// asks in plain English; the brain (/api/editor-agent/chat) returns the next
// step (text and/or one tool call); we execute non-destructive tools against the
// editor through the bridge and feed the observation back, looping until the
// model stops. Destructive tools pause for the user's approval first. The lawyer
// watches each action happen live in the editor.
//
// Message history is kept in OpenAI tool-calling shape so it round-trips through
// the brain (assistant messages carry tool_calls; results come back as `tool`
// messages keyed by tool_call_id).

const MAX_STEPS = 12;
const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

// Human labels for the live "agent working" chip.
const ACTIVITY_LABEL = {
  reading: 'Reading the document…',
  editing: 'Making the edit…',
  typing: 'Typing…',
  working: 'Working in the document…',
};

async function brain(messages, editorState, screenshot, windowDims) {
  const res = await fetch(`${API_BASE}/api/editor-agent/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify({ messages, editor_state: editorState, screenshot, window: windowDims }),
  });
  if (!res.ok) {
    const txt = await res.text().catch(() => '');
    throw new Error(`assistant ${res.status}: ${txt.slice(0, 160)}`);
  }
  const data = await res.json();
  return data.message;
}

// A compact, user-facing label for a proposed tool call.
function describe(name, args) {
  const t = toolByName(name);
  const base = t ? t.description.replace(/\s*\(Destructive.*$/, '') : name;
  try {
    const keys = Object.keys(args || {});
    if (keys.length) return `${base} — ${keys.map((k) => `${k}: ${JSON.stringify(args[k])}`).join(', ')}`;
  } catch { /* ignore */ }
  return base;
}

export default function EditorAgentPanel({ bridge }) {
  // `view` is the visible timeline; `history` is the raw OpenAI-shape messages.
  const [view, setView] = useState([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [activity, setActivity] = useState(null); // { phase } — the live "agent working" chip
  const [approval, setApproval] = useState(null); // { name, args, resolve }
  const historyRef = useRef([]);

  // Called by the bridge as it drives the editor: surface the phase and light a
  // "glow" over the editor canvas at the action's on-screen point (advanced mode).
  function onAct(info) {
    if (!info) return;
    setActivity(info.phase || 'working');
    try {
      if (typeof info.sx === 'number' && typeof info.sy === 'number') {
        window.dispatchEvent(new CustomEvent('lx:editor-glow', { detail: { sx: info.sx, sy: info.sy, phase: info.phase } }));
      } else {
        window.dispatchEvent(new CustomEvent('lx:editor-glow', { detail: { phase: info.phase } }));
      }
    } catch { /* glow is best-effort */ }
  }

  function pushView(entry) { setView((v) => [...v, entry]); }

  function askApproval(name, args) {
    return new Promise((resolve) => setApproval({ name, args, resolve }));
  }
  function answerApproval(ok) {
    const a = approval;
    setApproval(null);
    if (a) a.resolve(ok);
  }

  async function execToolCall(tc) {
    const name = tc.name;
    let args = {};
    try { args = tc.arguments ? JSON.parse(tc.arguments) : {}; } catch { args = {}; }
    const tool = toolByName(name);
    if (!tool) {
      pushView({ kind: 'action', name, text: `Unknown tool: ${name}`, ok: false });
      return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify({ ok: false, error: 'unknown tool' }) };
    }

    if (tool.destructive) {
      pushView({ kind: 'approval-asked', name, text: describe(name, args) });
      const ok = await askApproval(name, args);
      if (!ok) {
        pushView({ kind: 'action', name, text: `Skipped: ${describe(name, args)}`, ok: false });
        return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify({ ok: false, declined: true, note: 'user did not approve' }) };
      }
    }

    const obs = bridge ? await bridge.runTool(tool, args, onAct) : { ok: false, error: 'editor not ready' };
    setActivity(null);
    window.dispatchEvent(new CustomEvent('lx:editor-glow', { detail: { phase: null } }));
    pushView({ kind: 'action', name, text: describe(name, args), ok: !!obs.ok });
    return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify(obs).slice(0, 4000) };
  }

  async function run(userText) {
    if (!userText.trim() || busy) return;
    setBusy(true);
    pushView({ kind: 'user', text: userText });
    historyRef.current.push({ role: 'user', content: userText });

    try {
      for (let step = 0; step < MAX_STEPS; step += 1) {
        let editorState = null;
        try { editorState = bridge ? await bridge.docInspect() : null; } catch { editorState = null; }
        // Capture what the editor currently shows so the model can SEE the page
        // and point at empty space / specific text. Null if the tab is hidden.
        let screenshot = null, windowDims = null;
        try { screenshot = bridge ? await bridge.screenshotDataUrl() : null; } catch { screenshot = null; }
        try { windowDims = bridge ? await bridge.windowDims() : null; } catch { windowDims = null; }
        if (screenshot) setActivity('reading');

        const msg = await brain(historyRef.current, editorState, screenshot, windowDims);
        const toolCalls = msg.tool_calls || [];

        // Record the assistant turn in OpenAI shape for the next round.
        historyRef.current.push({
          role: 'assistant',
          content: msg.content || '',
          ...(toolCalls.length
            ? { tool_calls: toolCalls.map((tc) => ({ id: tc.id, type: 'function', function: { name: tc.name, arguments: tc.arguments } })) }
            : {}),
        });

        if (msg.content) pushView({ kind: 'assistant', text: msg.content });

        if (!toolCalls.length) break; // model is done

        // Execute each returned tool call (the brain is told to send one at a time).
        for (const tc of toolCalls) {
          const toolMsg = await execToolCall(tc);
          historyRef.current.push(toolMsg);
        }
      }
    } catch (e) {
      pushView({ kind: 'error', text: String(e.message || e) });
    } finally {
      setBusy(false);
      setActivity(null);
      window.dispatchEvent(new CustomEvent('lx:editor-glow', { detail: { phase: null } }));
    }
  }

  function onSubmit(e) {
    e.preventDefault();
    const text = input;
    setInput('');
    run(text);
  }

  return (
    <aside className="eap">
      <header className="eap-head">
        <span className="eap-title">AI assistant</span>
        <span className="eap-sub">Ask me to review or edit this PDF</span>
      </header>

      <div className="eap-log">
        {view.length === 0 && (
          <div className="eap-empty">
            Try: “highlight every mention of the indemnity clause”, “redact all client names”,
            or “what does page 3 say?”
          </div>
        )}
        {view.map((m, i) => (
          <div key={i} className={`eap-msg eap-msg--${m.kind}`}>
            {m.kind === 'action' && <span className={`eap-dot${m.ok ? '' : ' eap-dot--off'}`} />}
            <span className="eap-text">{m.text}</span>
          </div>
        ))}
        {busy && !approval && (
          <div className="eap-activity">
            <span className="eap-activity-dot" />
            <span className="eap-text">{ACTIVITY_LABEL[activity] || 'Working in the document…'}</span>
          </div>
        )}
        {approval && (
          <div className="eap-approve">
            <div className="eap-approve-text">Approve this change?</div>
            <div className="eap-approve-detail">{describe(approval.name, approval.args)}</div>
            <div className="eap-approve-actions">
              <button type="button" className="eap-btn eap-btn--primary" onClick={() => answerApproval(true)}>Approve</button>
              <button type="button" className="eap-btn" onClick={() => answerApproval(false)}>Skip</button>
            </div>
          </div>
        )}
      </div>

      <form className="eap-input" onSubmit={onSubmit}>
        <input
          type="text"
          value={input}
          disabled={busy}
          placeholder="Ask the assistant…"
          onChange={(e) => setInput(e.target.value)}
        />
        <button type="submit" className="eap-send" disabled={busy || !input.trim()}>Send</button>
      </form>
    </aside>
  );
}

// Re-export so a consumer can show the vocabulary if needed.
export { EDITOR_TOOLS };
