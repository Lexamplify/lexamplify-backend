import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import WordCraftEditor from '../components/editor/WordCraftEditor.jsx';
import PdfCraftEditor from '../components/editor/PdfCraftEditor.jsx';
import EditorAgentPanel from '../components/editor/EditorAgentPanel.jsx';
import '../styles/unifiedEditor.css';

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
  const wordBridgeRef = useRef(null);
  const pdfObjectUrlRef = useRef(null);

  // Open a local PDF: hand the editor a blob: URL (same-origin, so the bridge's
  // file.open can fetch it). We keep the object URL to revoke on replacement.
  function onPickPdf(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (pdfObjectUrlRef.current) URL.revokeObjectURL(pdfObjectUrlRef.current);
    const url = URL.createObjectURL(file);
    pdfObjectUrlRef.current = url;
    setPdfUrl(url);
  }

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
            <span className="ued-hint" title="The AI assistant drives the PDF editor">
              AI assistant works in the PDF tab
            </span>
          )}
          {mode === 'pdf' && (
            <button
              type="button"
              className={`ued-ai-toggle${aiOpen ? ' ued-ai-toggle--on' : ''}`}
              onClick={() => setAiOpen((v) => !v)}
              title="Toggle the AI assistant"
            >
              {aiOpen ? 'Hide AI' : 'AI assistant'}
            </button>
          )}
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
              <strong>Reading view.</strong> The formatting toolbar is hidden on small screens. For full Word editing,
              open this on a desktop or switch your browser to desktop site mode.
            </>
          )}
        </div>
      )}
      <div className="ued-stage">
        <section className={`ued-pane${mode === 'word' ? ' ued-pane--active' : ''}`} hidden={mode !== 'word'}>
          <WordCraftEditor
            docId="scratch"
            ribbonHidden={isMobile}
            onBridge={(b) => { wordBridgeRef.current = b; }}
          />
        </section>
        <section className={`ued-pane ued-pane--split${mode === 'pdf' ? ' ued-pane--active' : ''}`} hidden={mode !== 'pdf'}>
          {mode === 'pdf' || pdfBridge ? (
            <PdfCraftEditor
              fileUrl={pdfUrl}
              previewOnly={isMobile}
              onBridge={(b) => setPdfBridge(b)}
            />
          ) : null}
          {aiOpen && <EditorAgentPanel bridge={pdfBridge} />}
        </section>
      </div>
    </div>
  );
}
