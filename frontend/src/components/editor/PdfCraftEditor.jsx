import { useEffect, useRef, useState } from 'react';
import { PdfCraftBridge } from '../../collab/pdfcraftBridge.js';

// The branded LexAmplify PDF (PdfCraft) WASM build, served from the frontend's
// public dir at /lexamplify-pdf/. `?control` installs window.pdfcraft (the host
// bridge) and `?embedded` strips the standalone window chrome.
const PDF_BASE = `${import.meta.env.BASE_URL}lexamplify-pdf/index.html`;

function buildSrc({ fileUrl, webgl }) {
  const params = ['control', 'embedded'];
  if (webgl) params.push('webgl');
  if (fileUrl) params.push(`file=${encodeURIComponent(fileUrl)}`);
  return `${PDF_BASE}?${params.join('&')}`;
}

// Like WordCraft, the editor prefers WebGPU and falls back to WebGL2 (?webgl).
// WebGL2 is near-universal; WebGPU is not, and a missing adapter hangs the app
// on load. Use WebGPU only when an adapter is actually available.
async function hasWebGpu() {
  try { return !!(navigator.gpu && (await navigator.gpu.requestAdapter())); } catch { return false; }
}

// On a phone, PdfCraft's desktop chrome (tool rail, side panels, menu bar) eats
// the screen and the page becomes an unusable sliver. Strip it down to a clean
// read-only preview: editing on mobile happens through the AI assistant, or the
// user switches to desktop. Verified recipe against the editor's control API.
async function applyPreviewMode(bridge) {
  try {
    await bridge.request('ui.set', { key: 'left', value: 'closed' });
    await new Promise((r) => setTimeout(r, 200));
    await bridge.request('ui.panel', { panel: 'side', open: false });
    await new Promise((r) => setTimeout(r, 200));
    const st = await bridge.request('ui.state');
    // toggle only if the chrome is still showing, so we never turn it back on
    if (!st?.hidden_interface?.menubar) {
      await bridge.request('ui.command', { id: 'view.toggle_interface' });
      await new Promise((r) => setTimeout(r, 350));
    }
    await bridge.request('ui.command', { id: 'view.zoom.fit_width' });
  } catch { /* best effort — a preview that keeps its chrome is still usable */ }
}

export default function PdfCraftEditor({ fileUrl, onBridge, onReady, onError, previewOnly = false }) {
  const iframeRef = useRef(null);
  const bridgeRef = useRef(null);
  const [src, setSrc] = useState(null);
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const triedWebglRef = useRef(false);
  const [glow, setGlow] = useState(null); // { sx, sy } where the agent is acting
  const [agentActive, setAgentActive] = useState(false);

  // The agent panel emits lx:editor-glow as it drives the editor. Light a glow at
  // the action's on-screen point and show an "AI editing" ring (advanced mode).
  useEffect(() => {
    let clearTimer = null;
    const onGlow = (e) => {
      const d = e.detail || {};
      if (!d.phase) { setGlow(null); setAgentActive(false); return; }
      setAgentActive(true);
      if (typeof d.sx === 'number' && typeof d.sy === 'number') {
        setGlow({ sx: d.sx, sy: d.sy, phase: d.phase });
        if (clearTimer) clearTimeout(clearTimer);
        clearTimer = setTimeout(() => setGlow(null), 2200);
      }
    };
    window.addEventListener('lx:editor-glow', onGlow);
    return () => { window.removeEventListener('lx:editor-glow', onGlow); if (clearTimer) clearTimeout(clearTimer); };
  }, []);

  // Choose the render backend once.
  useEffect(() => {
    let alive = true;
    hasWebGpu().then((gpu) => {
      if (!alive) return;
      if (!gpu) triedWebglRef.current = true;
      setSrc(buildSrc({ fileUrl, webgl: !gpu }));
    });
    return () => { alive = false; };
    // fileUrl intentionally only seeds the initial src; later changes are pushed
    // through the bridge (openUrl) so the WASM isn't reloaded.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!src) return undefined;
    let cancelled = false;
    const iframe = iframeRef.current;
    if (!iframe) return undefined;

    const bridge = new PdfCraftBridge(iframe);
    bridgeRef.current = bridge;
    let booted = false;

    function boot() {
      if (booted) return;
      booted = true;
      bridge
        .whenReady(120000)
        .then(() => {
          if (cancelled) return;
          setStatus('ready');
          onReady?.();
          onBridge?.(bridge);
        })
        .catch(() => {
          if (cancelled) return;
          // The control API never answered. Still hand the bridge up so callers
          // can retry; the frame may yet come alive.
          setStatus('ready');
          onBridge?.(bridge);
        });
    }

    // If the engine artifact is missing, the SPA '* -> /index.html' rewrite
    // answers /lexamplify-pdf/index.html with the main app shell, so the iframe
    // would render the whole app inside itself. Same-origin here, so we can tell
    // the engine (a <canvas>) from the app shell and surface a clear error.
    function engineMissing() {
      try {
        const doc = iframe.contentDocument;
        if (!doc || !doc.documentElement) return false;
        if (doc.querySelector('canvas')) return false;
        const head = (doc.documentElement.innerHTML || '').slice(0, 4000);
        const looksLikeApp = !!doc.getElementById('root') || /src\/main\.jsx|@react-refresh|assets\/index-/.test(head);
        return looksLikeApp;
      } catch { return false; } // cross-origin: assume the engine is fine
    }

    function onFrameLoad() {
      if (engineMissing()) { if (!cancelled) { setStatus('error'); onError?.(); } return; }
      boot();
    }

    if (iframe.contentWindow && bridge.api) boot();
    iframe.addEventListener('load', onFrameLoad);
    const kick = setTimeout(boot, 400);

    // WebGPU chosen but never ready -> fall back to WebGL2 once. The wasm is
    // cached by URL, so reloading with ?webgl re-inits without re-downloading.
    let fallback = null;
    if (!triedWebglRef.current) {
      fallback = setTimeout(() => {
        if (cancelled || bridge.isReady()) return;
        triedWebglRef.current = true;
        booted = false;
        setSrc(buildSrc({ fileUrl, webgl: true }));
      }, 18000);
    }

    return () => {
      cancelled = true;
      iframe.removeEventListener('load', onFrameLoad);
      clearTimeout(kick);
      if (fallback) clearTimeout(fallback);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src]);

  // Preview mode can only be fully applied once a document is open: the editor
  // refuses view.toggle_interface ("disabled right now") on the Home screen, so
  // applying it only at boot leaves the full desktop chrome in place the moment
  // the user actually opens a PDF. Watch for the document and re-apply, then
  // stand down so we never fight a user who brings the chrome back (F8).
  useEffect(() => {
    if (!previewOnly || status !== 'ready') return undefined;
    let stop = false;
    let timer = null;
    let first = true;
    const tick = async () => {
      if (stop) return;
      const bridge = bridgeRef.current;
      if (bridge?.isReady()) {
        try {
          const st = await bridge.request('ui.state');
          const hasDoc = Array.isArray(st?.documents) && st.documents.length > 0;
          if (st?.hidden_interface?.menubar) {
            if (hasDoc) { stop = true; return; }
          } else if (hasDoc || first) {
            await applyPreviewMode(bridge);
          }
          first = false;
        } catch { /* the frame may still be waking up; try again */ }
      }
      if (!stop) timer = setTimeout(tick, 2000);
    };
    tick();
    return () => { stop = true; if (timer) clearTimeout(timer); };
  }, [previewOnly, status]);

  // Open a file chosen after boot.
  //
  // This used to push the URL through the bridge "rather than reloading the
  // WASM" - and silently did nothing. The editor's file.open command ignores
  // the arguments handed to it (verified live: it answers {ran:'file.open'}
  // and opens no document), so after the editor had booted, picking a PDF left
  // the user looking at the Home screen with no error. The ONLY way in is the
  // ?file= parameter at load, so reload the frame with it. We still try the
  // bridge first and only reload if the document did not actually appear, so a
  // future editor build that honours the argument costs nothing.
  useEffect(() => {
    if (status !== 'ready' || !fileUrl) return undefined;
    let dropped = false;
    (async () => {
      const bridge = bridgeRef.current;
      try { if (bridge?.isReady()) await bridge.openUrl(fileUrl); } catch { /* fall through to the reload */ }
      // "Is a document open?" is the wrong question: the PREVIOUS document is
      // still open, so that check passes while the new file never loads and the
      // assistant then answers about the wrong document. Compare names.
      const expected = decodeURIComponent(String(fileUrl).split('?')[0].split('/').pop() || '');
      for (let i = 0; i < 6 && !dropped; i += 1) {
        await new Promise((r) => setTimeout(r, 400));
        let open = false;
        try {
          const st = await bridge.request('ui.state');
          open = (st?.documents || []).some((d) => String(d?.name || '') === expected);
        } catch { open = false; }
        if (open) return;
      }
      if (!dropped) setSrc(buildSrc({ fileUrl, webgl: true }));
    })();
    return () => { dropped = true; };
  }, [status, fileUrl]);

  return (
    <div className={`pce${agentActive ? ' pce--agent' : ''}`}>
      {agentActive && (
        <div className="pce-agent-ring" aria-hidden="true">
          <div className="pce-agent-frame" />
          <div className="pce-agent-marquee">
            <div className="pce-agent-track">
              {Array.from({ length: 10 }).map((_, i) => (
                <span key={i} className="pce-agent-chip"><span className="pce-agent-pulse" />Agent is working</span>
              ))}
            </div>
          </div>
        </div>
      )}
      {glow && (
        <div className="pce-glow" style={{ left: `${glow.sx}px`, top: `${glow.sy}px` }} aria-hidden="true" />
      )}
      {status === 'loading' && (
        <div className="pce-overlay">
          <div className="pce-spinner" />
          <div className="pce-loadtext">Loading the PDF editor…</div>
          <div className="pce-loadsub">First time can take a moment — it caches after that.</div>
        </div>
      )}
      {status === 'error' && (
        <div className="pce-overlay">
          <div className="pce-loadtext">The PDF editor could not load.</div>
          <div className="pce-loadsub">
            The editor engine isn’t available on this build. Try refreshing the page.
            If it keeps happening, let support know — the editor assets may be missing
            from this deployment.
          </div>
        </div>
      )}
      {src && status !== 'error' && (
        <iframe
          ref={iframeRef}
          title="LexAmplify PDF editor"
          src={src}
          allow="fullscreen; clipboard-read; clipboard-write"
          className="pce-frame"
        />
      )}
    </div>
  );
}
