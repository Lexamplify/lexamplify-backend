import { useRef, useState } from 'react';
import { EDITOR_TOOLS, toolByName, toolDefs } from '../../agent/editorTools.js';
import { WORD_TOOLS } from '../../agent/wordTools.js';
import { runWordTool } from '../../collab/wordAgentRunner.js';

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

// Vision workflows spend steps on zoom / look / act / verify, so give the
// loop room; it still stops as soon as the model stops calling tools.
const MAX_STEPS = 18;
const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

// Human labels for the live "agent working" chip.
const ACTIVITY_LABEL = {
  reading: 'Reading the document…',
  editing: 'Making the edit…',
  typing: 'Typing…',
  working: 'Working in the document…',
};

async function brain(messages, editorState, screenshot, windowDims, surface) {
  const res = await fetch(`${API_BASE}/api/editor-agent/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    // Send OUR tool list: the side that executes a tool is the only honest
    // source of truth for which tools exist. The server's own list was written
    // for a headless loop and named tools this app cannot run.
    body: JSON.stringify({ messages, editor_state: editorState, screenshot, window: windowDims, surface,
      tools: surface === 'word' ? undefined : toolDefs() }),
  });
  if (!res.ok) {
    // An advocate was being shown the raw error body, e.g.
    //   assistant 502: {"error": true, "code": "SERVER_ERROR", "request_id": ...
    // The server already writes a sentence meant for them; show that, and keep
    // the reference only where there is one to quote to support.
    const txt = await res.text().catch(() => '');
    let body = null;
    try { body = JSON.parse(txt); } catch { /* not JSON - fall back below */ }
    if (body && body.message) {
      const ref = body.request_id ? ` (reference ${body.request_id})` : '';
      throw new Error(`${body.message}${ref}`);
    }
    if (res.status >= 500) {
      throw new Error('The assistant could not be reached just now. Your document is untouched — please try again in a moment.');
    }
    throw new Error(`The assistant could not handle that (${res.status}).`);
  }
  const data = await res.json();
  return data.message;
}

// Plain English for a proposed/completed action. The approval prompt and the
// activity log are read by a lawyer, so never show raw tool names or fractions.
function spotWords(fx, fy) {
  if (typeof fx !== 'number' || typeof fy !== 'number') return '';
  const v = fy < 0.33 ? 'top' : fy > 0.66 ? 'bottom' : 'middle';
  const h = fx < 0.33 ? 'left' : fx > 0.66 ? 'right' : 'centre';
  return ` (${v} ${h} of the page)`;
}
const KIND_WORDS = {
  highlight: 'Highlight', underline: 'Underline', strikeout: 'Strike through',
  squiggly: 'Underline (squiggly)', freehand_highlight: 'Highlight',
  box: 'Draw a box around', rectangle: 'Draw a box around', circle: 'Circle', oval: 'Circle',
  arrow: 'Draw an arrow', line: 'Draw a line', callout: 'Add a callout',
  note: 'Add a note', textbox: 'Add a text box',
};
function describe(name, a = {}) {
  const q = (s) => `\u201c${String(s ?? '').slice(0, 60)}\u201d`;
  switch (name) {
    case 'place_text': case 'add_text': return `Add the text ${q(a.text)}${spotWords(a.fx, a.fy)}`;
    case 'place_note': case 'add_note': return `Add a note ${q(a.text)}${spotWords(a.fx, a.fy)}`;
    case 'annotate': {
      const w = KIND_WORDS[a.kind] || `Add a ${a.kind}`;
      const where = spotWords(a.fx ?? a.fx1, a.fy ?? a.fy1);
      return a.text ? `${w} ${q(a.text)}${where}` : `${w} the marked text${where}`;
    }
    case 'highlight_area': return `Highlight that text${spotWords(a.fx1, a.fy1)}`;
    case 'strike_area': return `Strike through that text${spotWords(a.fx1, a.fy1)}`;
    case 'redact_area': return `Mark that text for redaction${spotWords(a.fx1, a.fy1)}`;
    case 'highlight_region': return `Highlight the ${a.position || 'heading'}`;
    case 'strike_region': return `Strike through the ${a.position || 'heading'}`;
    case 'redact_region': return `Mark the ${a.position || 'heading'} for redaction`;
    case 'rotate_page': return `Rotate ${a.page ? `page ${a.page}` : 'this page'}`;
    case 'delete_page': return `Delete ${a.page ? `page ${a.page}` : 'this page'} \u2014 it will be removed`;
    case 'insert_blank_page': return 'Insert a blank page';
    case 'export': return `Export the document as ${String(a.format || 'pdf').toUpperCase()}`;
    case 'run_command': return `Run the editor command \u201c${a.id}\u201d`;
    case 'set_zoom': return `Zoom to ${a.level}`;
    case 'scroll': return `Scroll ${a.direction || 'down'}`;
    case 'go_to_page': return `Go to page ${a.page}`;
    case 'inspect': return 'Check the document';
    case 'inspect_ui': return `Look over the editor${a.query ? ` for ${q(a.query)}` : ''}`;
    case 'screenshot': return 'Look at the page';
    case 'find_command': return `Look up editor commands for ${q(a.query)}`;
    case 'click_widget': return `Click ${q(a.label)}`;
    case 'type_text': return `Type ${q(a.text)}`;
    case 'press_key': return `Press ${a.key}`;
    case 'activate_tool': return `Pick up the ${a.id} tool`;
    case 'click_pos': return `Click on the page${spotWords(a.fx, a.fy)}`;
    case 'list_commands': return 'List the editor commands';
    // Word drafting surface
    case 'read_document': return 'Read the draft';
    case 'read_selection': return 'Read what you have selected';
    case 'replace_text': return `Replace ${q(a.find)} with ${q(a.replace)}`;
    case 'select_text': return `Select ${q(a.text)}`;
    case 'insert_text': return `Type ${q(a.text)} into the draft`;
    case 'format_selection': return `Make the selected text ${a.style}`;
    case 'replace_document': return 'Replace the WHOLE draft with a new version \u2014 the current text is lost';
    case 'undo': return 'Undo the last change';
    default: return String(name).replace(/_/g, ' ');
  }
}

const WORD_BY_NAME = new Map(WORD_TOOLS.map((t) => [t.function.name, { name: t.function.name, destructive: t.function.name === 'replace_document' }]));



// run_command can be anything from "word count" to "delete pages", so approval
// is decided by the command itself rather than the tool. Only genuinely
// changing/irreversible commands interrupt the user.
const DESTRUCTIVE_CMD = /(^page\.(delete|cut|crop|extract|split|replace|scale|reverse|number))|(^redact\.(apply|pages|sanitize))|(^protect\.)|(^edit\.(watermark|background|header_footer|bates))|(^form\.(clear|flatten))|(^optimize\.)|(^sign\.(digital|certify))|(^comment\.flatten)|(^standards\.)|(^prepress\.)|(remove)|(^ocr\.)|(^a11y\.autotag)/i;
// The Word surface has its own vocabulary: the commands that lose work are the
// ones that close/replace the document, bulk-accept or reject tracked changes,
// or change protection.
const WORD_DESTRUCTIVE_CMD = /(^file\.(close|new|newFromTemplate|open|protect|recover))|(^document\.setText)|(^review\.(acceptAll|rejectAll|stopTracking))|(^edit\.replaceAll)|(^mailings\.(merge|finish))|(delete)|(remove)|(clearAll)/i;
function needsApproval(tool, args, isWord) {
  if (tool.name === 'run_command') {
    const id = String(args?.id || '');
    return isWord ? WORD_DESTRUCTIVE_CMD.test(id) : DESTRUCTIVE_CMD.test(id);
  }
  return !!tool.destructive;
}

// Hard guard: the agent once answered "change spectrum to lexamplify" by stamping
// that sentence onto the page as a note. Placing text that merely echoes what the
// user just asked for is never a correct edit, so refuse it in the client - the
// prompt forbids it, this makes it impossible.
const INSTRUCTION_WORDS = /\b(change|replace|edit|update|correct|rename|fix|make|set|add)\b/i;
function echoesTheRequest(text, lastUserText) {
  const t = String(text || '').trim().toLowerCase();
  const u = String(lastUserText || '').trim().toLowerCase();
  if (t.length < 8) return false;
  // Only an ECHO when the placed text is essentially the whole request, not a short
  // word that happens to appear in it ("CONFIDENTIAL" in "add a confidential stamp").
  if (u && (t.includes(u) || u.includes(t)) && t.length >= 0.6 * Math.max(t.length, u.length)) return true;
  // "Change "spectrum" to "lexamplify" at top of the first page" - an imperative
  // aimed at the editor, not content for the document.
  return INSTRUCTION_WORDS.test(t) && /\bto\b|\binto\b/.test(t) && /["\u201c\u201d']/.test(t);
}
const PLACES_TEXT = new Set(['place_text', 'add_text', 'place_note', 'add_note', 'type_text']);

export default function EditorAgentPanel({ bridge, surface = 'pdf' }) {
  const isWord = surface === 'word';
  // `view` is the visible timeline; `history` is the raw OpenAI-shape messages.
  const [view, setView] = useState([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [activity, setActivity] = useState(null); // { phase } — the live "agent working" chip
  const [approval, setApproval] = useState(null); // { name, args, resolve }
  const historyRef = useRef([]);
  const lastUserRef = useRef('');
  // Which document the conversation so far was built against. The panel used to
  // keep its history forever, so after a different PDF was opened the model still
  // saw "Replace Spectrum with LexAmplify - done" from the previous document and
  // answered "the text has been changed" WITHOUT calling any tool. The new
  // document still said Spectrum. History belongs to one document.
  const docKeyRef = useRef(null);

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
    let args;
    try { args = tc.arguments ? JSON.parse(tc.arguments) : {}; } catch { args = {}; }
    const tool = isWord ? WORD_BY_NAME.get(name) : toolByName(name);
    if (!tool) {
      pushView({ kind: 'action', name, text: `Unknown tool: ${name}`, ok: false });
      return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify({ ok: false, error: 'unknown tool' }) };
    }

    if (needsApproval(tool, args, isWord)) {
      pushView({ kind: 'approval-asked', name, text: describe(name, args) });
      const ok = await askApproval(name, args);
      if (!ok) {
        pushView({ kind: 'action', name, text: `Skipped: ${describe(name, args)}`, ok: false });
        return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify({ ok: false, declined: true, note: 'user did not approve' }) };
      }
    }

    // Refuse to stamp the user's own instruction onto the document.
    if (PLACES_TEXT.has(name) && echoesTheRequest(args?.text, lastUserRef.current)) {
      const why = 'That is the instruction, not document content - carrying it out instead.';
      pushView({ kind: 'action', name, text: `Refused: writing \u201c${String(args.text).slice(0, 48)}\u201d onto the page`, ok: false });
      return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify({ ok: false, error: why
        + ' If the user wants wording changed, call replace_text(find, replace). Never add a note that repeats the request.' }) };
    }

    let obs;
    if (!bridge) obs = { ok: false, error: 'editor not ready' };
    else if (isWord) obs = await runWordTool(bridge, name, args, (phase) => onAct({ phase: 'working', label: phase }));
    else obs = await bridge.runTool(tool, args, onAct);
    setActivity(null);
    window.dispatchEvent(new CustomEvent('lx:editor-glow', { detail: { phase: null } }));
    const why = obs.ok ? '' : ` \u2014 ${String(obs.error || obs.result || 'did not take effect').slice(0, 120)}`;
    pushView({ kind: 'action', name, text: `${describe(name, args)}${why}`, ok: !!obs.ok });
    return { role: 'tool', tool_call_id: tc.id, content: JSON.stringify(obs).slice(0, 4000) };
  }

  // Identify the open document from the editor itself, so this holds however it
  // was opened - the file picker, a reload, or the bridge.
  async function currentDocKey() {
    try {
      const st = await bridge?.request?.('ui.state');
      const a = st?.active || {};
      return String(a.path || a.name || a.title || (st?.home ? 'home' : '')) || null;
    } catch { return null; }
  }

  async function run(userText) {
    if (!userText.trim() || busy) return;
    setBusy(true);
    const key = await currentDocKey();
    if (key && docKeyRef.current && key !== docKeyRef.current) {
      historyRef.current = [];
      pushView({ kind: 'note', text: 'New document opened - starting a fresh conversation.' });
    }
    if (key) docKeyRef.current = key;
    pushView({ kind: 'user', text: userText });
    lastUserRef.current = userText;
    historyRef.current.push({ role: 'user', content: userText });

    let ranOut = true;
    try {
      // Asked to read a page it was not on, the model called inspect fourteen
      // times in a row and answered nothing - fifteen model calls billed for a
      // turn that produced no work. The same call, with the same arguments,
      // three times running means it is stuck, not making progress.
      const recent = [];
      for (let step = 0; step < MAX_STEPS; step += 1) {
        let editorState = null;
        let screenshot = null, windowDims = null;
        if (isWord) {
          // A draft is text: no screenshot, no coordinates. Give the model the
          // shape of the document so it knows whether there is anything to edit.
          try {
            const t = bridge ? bridge.text() : '';
            editorState = { characters: t.length, words: t.trim() ? t.trim().split(/\s+/).length : 0, has_selection: !!(bridge && bridge.selection()) };
          } catch { editorState = null; }
        } else {
          try { editorState = bridge ? await bridge.docInspect() : null; } catch { editorState = null; }
          // Capture what the editor currently shows so the model can SEE the page
          // and point at empty space / specific text. Null if the tab is hidden.
          try { screenshot = bridge ? await bridge.screenshotDataUrl() : null; } catch { screenshot = null; }
          try { windowDims = bridge ? await bridge.windowDims() : null; } catch { windowDims = null; }
          if (screenshot) setActivity('reading');
        }

        const msg = await brain(historyRef.current, editorState, screenshot, windowDims, surface);
        const toolCalls = msg.tool_calls || [];

        const sig = toolCalls.map((t) => `${t.function?.name}:${t.function?.arguments}`).join('|');
        if (sig) {
          recent.push(sig);
          if (recent.length >= 3 && recent.slice(-3).every((x) => x === sig)) {
            pushView({ kind: 'error', text: 'I kept repeating the same step without getting anywhere, so I stopped rather than keep going. Tell me what to try instead.' });
            ranOut = false;
            break;
          }
        }

        // Record the assistant turn in OpenAI shape for the next round.
        historyRef.current.push({
          role: 'assistant',
          content: msg.content || '',
          ...(toolCalls.length
            ? { tool_calls: toolCalls.map((tc) => ({ id: tc.id, type: 'function', function: { name: tc.name, arguments: tc.arguments } })) }
            : {}),
        });

        if (msg.content) pushView({ kind: 'assistant', text: msg.content });

        if (!toolCalls.length) { ranOut = false; break; } // model is done

        // Execute each returned tool call (the brain is told to send one at a time).
        for (const tc of toolCalls) {
          const toolMsg = await execToolCall(tc);
          historyRef.current.push(toolMsg);
        }
      }
      if (ranOut) {
        pushView({ kind: 'error', text: `Stopped after ${MAX_STEPS} steps without finishing. Tell me the next step and I'll carry on.` });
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
            Try: “highlight the indemnity clause”, “add my name as author in a blank area”,
            “underline the first clause”, “add a watermark”, or “what does this page say?”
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
