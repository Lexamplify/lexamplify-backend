import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import WordCraftEditor from '../components/editor/WordCraftEditor.jsx';
import PdfCraftEditor from '../components/editor/PdfCraftEditor.jsx';
import EditorAgentPanel from '../components/editor/EditorAgentPanel.jsx';
import '../styles/unifiedEditor.css';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

// The LexAmplify unified editor: one workspace that switches between the Word
// editor (WordCraft) and the PDF editor (LexAmplify PDF / PdfCraft), both running
// as same-origin WASM iframes driven through their bridges. This is Phase 2 of
// the editor program — it orchestrates the two editors into a single app. AI
// (MCP) wiring over the bridges is Phase 3.

const MODES = [
  { key: 'word', label: 'Word', hint: 'Draft and edit documents' },
  { key: 'pdf', label: 'PDF', hint: 'Review and edit PDFs' },
];

// Phones get a read-only preview: PdfCraft's desktop chrome is unusable at that
// width, so manual editing is a desktop job and the AI assistant does the edits.
function useIsMobile(query = '(max-width: 820px)') {
  const [is, setIs] = useState(() => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(query).matches : false));
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const mq = window.matchMedia(query);
    const on = (e) => setIs(e.matches);
    mq.addEventListener ? mq.addEventListener('change', on) : mq.addListener(on);
    setIs(mq.matches);
    return () => { mq.removeEventListener ? mq.removeEventListener('change', on) : mq.removeListener(on); };
  }, [query]);
  return is;
}


// The Word tab is a scratch pad: its only store is this browser's localStorage.
// That key used to be a single shared "scratch", so every account signing in on
// the same machine opened the previous one's draft — confidential material on a
// shared chambers computer. Scope it to the signed-in user, and move any
// pre-existing shared draft under the current user so the work survives the
// change while the shared copy stops being readable by the next account.
const LEGACY_SCRATCH_KEY = 'lx-wcdoc-scratch';
function scratchDocId(userId) {
  return `scratch-${userId || 'anon'}`;
}
function migrateLegacyScratch(docId) {
  try {
    const legacy = localStorage.getItem(LEGACY_SCRATCH_KEY);
    if (!legacy) return;
    const key = `lx-wcdoc-${docId}`;
    if (!localStorage.getItem(key)) localStorage.setItem(key, legacy);
    localStorage.removeItem(LEGACY_SCRATCH_KEY);
  } catch { /* storage unavailable: nothing to migrate */ }
}

// Hand the finished draft to the browser as a file. The editor serialises on its
// own frame, so this can legitimately take a moment.
async function downloadDraft(bridge, ext, setBusy) {
  if (!bridge?.isReady?.()) return;
  setBusy(true);
  try {
    const bytes = await bridge.bytes(ext, 15000);
    if (!bytes || !bytes.length) { setBusy(false); return false; }
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `draft.${ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    return true;
  } finally {
    setBusy(false);
  }
}

export default function UnifiedEditor() {
  // The sidebar "PDF Editor" link lands here with ?mode=pdf so the PDF canvas and
  // its AI assistant are front and centre; without the param we default to Word.
  const isMobile = useIsMobile();
  const [searchParams] = useSearchParams();
  const initialMode = searchParams.get('mode') === 'pdf' ? 'pdf' : 'word';
  const [mode, setMode] = useState(initialMode);
  const [pdfUrl, setPdfUrl] = useState(null);
  const [aiOpen, setAiOpen] = useState(true);
  const [pdfBridge, setPdfBridge] = useState(null);
  const [wordBridge, setWordBridge] = useState(null);
  const { user } = useAuth();
  const wordDocId = scratchDocId(user?.id);
  const [saving, setSaving] = useState(false);
  const [saveNote, setSaveNote] = useState(null);
  const migratedRef = useRef(false);
  useEffect(() => {
    if (migratedRef.current || !user) return;
    migratedRef.current = true;
    migrateLegacyScratch(scratchDocId(user.id));
  }, [user]);
  const pdfObjectUrlRef = useRef(null);
  const [pdfFile, setPdfFile] = useState(null);

  // Open a local PDF: hand the editor a blob: URL (same-origin, so the bridge's
  // file.open can fetch it). We keep the object URL to revoke on replacement.
  function onPickPdf(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (pdfObjectUrlRef.current) URL.revokeObjectURL(pdfObjectUrlRef.current);
    const url = URL.createObjectURL(file);
    pdfObjectUrlRef.current = url;
    setPdfUrl(url);
    setPdfFile(file);
  }

  // Read the PDF's text once, server side, so the assistant can answer
  // questions about a 100- or 200-page document. Without this it can only see
  // the page on screen, which is useless on anything long. Best-effort: a
  // failure here costs the document tools, not the editor.
  useEffect(() => {
    const bridge = pdfBridge;
    if (!bridge || !pdfFile) return undefined;
    let dropped = false;
    (async () => {
      try {
        const body = new FormData();
        body.append('file', pdfFile, pdfFile.name || 'document.pdf');
        const res = await fetch(`${API_BASE}/api/editor-agent/index`, { method: 'POST', credentials: 'include', body });
        if (!res.ok) throw new Error(`index ${res.status}`);
        const info = await res.json();
        if (dropped) return;
        bridge.setDocIndex(info);
        // Hand the editor an http URL it can actually fetch. The blob: URL we
        // created for the picker is rejected by the editor's ?file= parameter,
        // so until this lands the document never opens at all.
        if (info.file_url) setPdfUrl(`${API_BASE}${info.file_url}`);
      } catch {
        if (!dropped) bridge.setDocIndex(null);
      }
    })();
    return () => { dropped = true; };
  }, [pdfBridge, pdfFile]);

  return (
    <div className="ued">
      <header className="ued-bar">
        <div className="ued-brand">LexAmplify Editor</div>
        <nav className="ued-tabs" role="tablist" aria-label="Editor mode">
          {MODES.map((m) => (
            <button
              key={m.key}
              type="button"
              role="tab"
              aria-selected={mode === m.key}
              title={m.hint}
              className={`ued-tab${mode === m.key ? ' ued-tab--active' : ''}`}
              onClick={() => setMode(m.key)}
            >
              {m.label}
            </button>
          ))}
        </nav>
        <div className="ued-actions">
          {mode === 'pdf' && (
            <label className="ued-open">
              Open PDF
              <input type="file" accept="application/pdf,.pdf" onChange={onPickPdf} hidden />
            </label>
          )}
          {mode === 'word' && (
            <button
              type="button"
              className="ued-open ued-open--btn"
              disabled={saving || !wordBridge}
              onClick={async () => {
                const ok = await downloadDraft(wordBridge, 'docx', setSaving);
                setSaveNote(ok ? 'Downloaded draft.docx' : 'The draft could not be exported.');
                setTimeout(() => setSaveNote(null), 4000);
              }}
              title="Download this draft as a Word file"
            >
              {saving ? 'Preparing\u2026' : 'Download .docx'}
            </button>
          )}
          {saveNote
            ? <span className="ued-hint">{saveNote}</span>
            : mode === 'word' && !isMobile && (
              <span className="ued-hint" title="This scratch draft is kept in this browser only. Download it to keep a copy.">
                Saved in this browser
              </span>
            )}
          <button
            type="button"
            className={`ued-ai-toggle${aiOpen ? ' ued-ai-toggle--on' : ''}`}
            onClick={() => setAiOpen((v) => !v)}
            title="Toggle the AI assistant"
          >
            {aiOpen ? 'Hide AI' : 'AI assistant'}
          </button>
        </div>
      </header>

      {/* Both editors stay mounted once visited so switching modes doesn't reboot
          the WASM; only the active one is shown. */}
      {isMobile && (
        <div className="ued-mobile-note">
          {mode === 'pdf' ? (
            <>
              <strong>Preview mode.</strong> Editing by hand needs a bigger screen — ask the AI assistant below to
              make changes, or open this on a desktop (or your browser&rsquo;s desktop site mode) for the full editor.
            </>
          ) : (
            <>
              <strong>Reading view.</strong> The formatting toolbar is hidden on small screens — ask the AI assistant
              below to edit the draft, or open this on a desktop for the full ribbon.
            </>
          )}
        </div>
      )}
      <div className="ued-stage">
        <section className={`ued-pane ued-pane--split${mode === 'word' ? ' ued-pane--active' : ''}`} hidden={mode !== 'word'}>
          <WordCraftEditor
            docId={wordDocId}
            ribbonHidden={isMobile}
            onBridge={setWordBridge}
          />
          {aiOpen && <EditorAgentPanel bridge={wordBridge} surface="word" />}
        </section>
        <section className={`ued-pane ued-pane--split${mode === 'pdf' ? ' ued-pane--active' : ''}`} hidden={mode !== 'pdf'}>
          {mode === 'pdf' || pdfBridge ? (
            <PdfCraftEditor
              fileUrl={pdfUrl}
              previewOnly={isMobile}
              onBridge={(b) => setPdfBridge(b)}
            />
          ) : null}
          {aiOpen && <EditorAgentPanel bridge={pdfBridge} surface="pdf" />}
        </section>
      </div>
    </div>
  );
}
