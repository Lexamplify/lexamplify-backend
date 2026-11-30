import { useEffect, useRef, useState } from 'react';
import { WordCraftBridge } from '../../collab/wordcraftBridge.js';

const WORDCRAFT_BASE = `${import.meta.env.BASE_URL}wordcraft/index.html`;
const snapKey = (docId) => `lx-wcdoc-${docId}`;

// Decide the render backend before loading. WordCraft prefers WebGPU but falls back to WebGL2
// with the ?webgl flag. WebGL2 is near-universal; WebGPU is not (and a missing/again-failing
// adapter makes the editor hang on "Loading…"). So: use WebGPU only when an adapter is actually
// available, otherwise WebGL2.
async function pickSrc() {
  try {
    if (navigator.gpu && (await navigator.gpu.requestAdapter())) return WORDCRAFT_BASE;
  } catch { /* fall through */ }
  return WORDCRAFT_BASE + '?webgl';
}

const RIBBON_HEIGHT = 160;

export default function WordCraftEditor({ docId, seedHtml, onBridge, onReady, onChange, ribbonHidden }) {
  const iframeRef = useRef(null);
  const bridgeRef = useRef(null);
  const [src, setSrc] = useState(null);
  const [status, setStatus] = useState('loading'); // loading | ready | error
  const triedWebglRef = useRef(false);

  // Choose the backend once.
  useEffect(() => {
    let alive = true;
    pickSrc().then((s) => { if (alive) { if (s.includes('?webgl')) triedWebglRef.current = true; setSrc(s); } });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!src) return undefined;
    let cancelled = false;
    const iframe = iframeRef.current;
    if (!iframe) return undefined;

    const bridge = new WordCraftBridge(iframe);
    bridgeRef.current = bridge;
    let booted = false;

    function removeInnerLoader() {
      try { iframe.contentDocument?.getElementById('wordcraft_loading')?.remove(); } catch { /* ignore */ }
    }

    function boot() {
      if (booted) return;
      booted = true;
      bridge
        .whenReady(120000)
        .then(() => {
          if (cancelled) return;
          removeInnerLoader();
          // Prefer the authoritative seed from the server (the draft's saved
          // content, or the template skeleton for a new draft) over this
          // browser's localStorage snapshot. localStorage is only a fallback
          // for when the server had nothing (offline / brand-new) — otherwise
          // a stale local copy would mask content saved from another device or
          // from the live Co-edit room.
          let saved = null;
          try { saved = localStorage.getItem(snapKey(docId)); } catch { saved = null; }
          const html = seedHtml || saved || '';
          if (html) bridge.loadHtml(html);
          setStatus('ready');
          onReady?.();
          onBridge?.(bridge);
        })
        .catch(() => { if (!cancelled) setStatus('ready'); onBridge?.(bridge); });
    }

    // When the WordCraft engine artifact is missing from the build, the SPA
    // rewrite ('** -> /index.html') answers /wordcraft/index.html with the main
    // app's shell, so the iframe renders the WHOLE app inside itself (or spins
    // for 120s). Same-origin here (the app iframes its own /wordcraft/), so we
    // can tell the engine from the app shell and surface a clear error instead.
    function engineMissing() {
      try {
        const doc = iframe.contentDocument;
        if (!doc || !doc.documentElement) return false;
        const hasEngine = !!doc.getElementById('wordcraft_loading') || !!doc.querySelector('canvas');
        if (hasEngine) return false;
        const head = (doc.documentElement.innerHTML || '').slice(0, 4000);
        const looksLikeApp = !!doc.getElementById('root') || /src\/main\.jsx|@react-refresh|assets\/index-/.test(head);
        return looksLikeApp;
      } catch { return false; }  // cross-origin: can't tell, assume the engine is fine
    }

    function onFrameLoad() {
      if (engineMissing()) { if (!cancelled) setStatus('error'); return; }
      boot();
    }

    if (iframe.contentWindow && bridge.api) boot();
    iframe.addEventListener('load', onFrameLoad);
    const kick = setTimeout(boot, 400);

    // If WebGPU was chosen but never becomes ready, fall back to WebGL2 once (the wasm is cached
    // by URL, so reloading with ?webgl re-inits quickly without re-downloading).
    let fallback = null;
    if (!triedWebglRef.current) {
      fallback = setTimeout(() => {
        if (cancelled || bridge.isReady()) return;
        triedWebglRef.current = true;
        booted = false;
        setSrc(WORDCRAFT_BASE + '?webgl');
      }, 18000);
    }

    return () => { cancelled = true; iframe.removeEventListener('load', onFrameLoad); clearTimeout(kick); if (fallback) clearTimeout(fallback); };
  }, [src, docId, seedHtml, onBridge, onReady]);

  // Ensure the draft lands once WordCraft is awake; retry until it has content.
  useEffect(() => {
    if (status !== 'ready') return undefined;
    const bridge = bridgeRef.current;
    let tries = 0;
    const id = setInterval(() => {
      tries += 1;
      if (!bridge.isReady()) return;
      try { iframeRef.current?.contentDocument?.getElementById('wordcraft_loading')?.remove(); } catch { /* ignore */ }
      const hasContent = (bridge.text() || '').trim().length > 0;
      if (hasContent || tries > 60) { clearInterval(id); return; }
      let saved = null;
      try { saved = localStorage.getItem(snapKey(docId)); } catch { saved = null; }
      const html = seedHtml || saved || '';
      if (html) bridge.loadHtml(html);
    }, 500);
    return () => clearInterval(id);
  }, [status, docId, seedHtml]);

  // Autosave: watch the revision; persist an HTML snapshot and report changes.
  useEffect(() => {
    if (status !== 'ready') return undefined;
    const bridge = bridgeRef.current;
    let lastRev = -1;
    const id = setInterval(() => {
      if (!bridge.isReady()) return;
      const rev = bridge.rev();
      if (rev === lastRev) return;
      lastRev = rev;
      const html = bridge.html();
      if (html) { try { localStorage.setItem(snapKey(docId), html); } catch { /* ignore */ } }
      onChange?.({ rev, html, text: bridge.text() });
    }, 1200);
    return () => clearInterval(id);
  }, [status, docId, onChange]);

  const cropStyle = ribbonHidden ? {
    marginTop: `-${RIBBON_HEIGHT}px`,
    height: `calc(100% + ${RIBBON_HEIGHT}px)`,
  } : {};

  return (
    <div className={`wce${ribbonHidden ? ' wce--ribbon-hidden' : ''}`}>
      {status === 'loading' && (
        <div className="wce-overlay">
          <div className="wce-spinner" />
          <div className="wce-loadtext">Loading the editor…</div>
          <div className="wce-loadsub">First time can take a moment — it caches after that.</div>
        </div>
      )}
      {status === 'error' && (
        <div className="wce-overlay">
          <div className="wce-loadtext">The document editor could not load.</div>
          <div className="wce-loadsub">
            The editor engine isn’t available on this build. Try refreshing the page.
            If it keeps happening, let support know — the editor assets may be missing
            from this deployment.
          </div>
        </div>
      )}
      {src && status !== 'error' && (
        <iframe
          ref={iframeRef}
          title="WordCraft editor"
          src={src}
          allow="fullscreen; clipboard-read; clipboard-write"
          className="wce-frame"
          style={cropStyle}
        />
      )}
    </div>
  );
}
