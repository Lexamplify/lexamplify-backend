import { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { HttpYProvider } from '../collab/ydocHttpProvider.js';
import { setIdentityFromUser, getIdentity, initials } from '../collab/identity.js';
import CollabEditor from '../components/editor/CollabEditor.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import * as Ic from '../icons.jsx';
import '../styles/collab-draft.css';

const API = import.meta.env.VITE_API_BASE_URL || '';

export default function CollabDraft() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();

  const [provider, setProvider] = useState(null);
  const [synced, setSynced] = useState(false);
  const [seedHtml, setSeedHtml] = useState('');
  const [title, setTitle] = useState('Shared document');
  const [err, setErr] = useState('');
  const [peers, setPeers] = useState([]);
  const [saveState, setSaveState] = useState('saved'); // saved | saving
  const saveTimer = useRef(null);

  useEffect(() => {
    if (user) setIdentityFromUser(user);
    let prov = null;
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}/api/collab/ydoc/${id}/open`, { credentials: 'include' });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.message || (res.status === 403 ? 'You don’t have access to this document.' : 'This document could not be opened.'));
        }
        const data = await res.json();
        if (!alive) return;
        setTitle(data.title || 'Shared document');
        setSeedHtml(data.html || '');
      } catch (e) {
        if (alive) setErr(e.message);
        return;
      }
      if (!alive) return;

      prov = new HttpYProvider(id);
      const me = getIdentity();
      prov.awareness.setLocalStateField('user', { name: me.name, color: me.color });
      prov.on('synced', () => { if (alive) setSynced(true); });

      const refreshPeers = () => {
        const seen = new Map();
        for (const st of prov.awareness.getStates().values()) {
          if (st?.user?.name) seen.set(st.user.name, st.user);
        }
        setPeers(Array.from(seen.values()));
      };
      prov.awareness.on('change', refreshPeers);
      refreshPeers();
      setProvider(prov);
    })();

    return () => {
      alive = false;
      clearTimeout(saveTimer.current);
      try { prov?.destroy(); } catch { /* ignore */ }
    };
  }, [id, user]);

  // Persist the merged content back to the draft (debounced) so co-edits land
  // in the draft's version history — not just in the live CRDT doc.
  const onEditor = useCallback((editor) => {
    const handler = () => {
      setSaveState('saving');
      clearTimeout(saveTimer.current);
      saveTimer.current = setTimeout(async () => {
        try {
          await fetch(`${API}/api/collab/ydoc/${id}/save`, {
            method: 'POST', credentials: 'include',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ html: editor.getHTML() }),
          });
        } catch { /* best-effort; the live doc still holds the content */ }
        setSaveState('saved');
      }, 1800);
    };
    editor.on('update', handler);
  }, [id]);

  if (err) {
    return (
      <div className="lx-page" style={{ maxWidth: 560 }}>
        <div className="lx-card lx-card--pad" style={{ borderColor: 'var(--risk)' }}>
          <h3 style={{ margin: '0 0 8px', fontFamily: 'var(--font-serif)' }}>Can’t open this document</h3>
          <p className="lx-muted" style={{ margin: '0 0 16px' }}>{err}</p>
          <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => navigate(`/draft/${id}`)}>← Back to the editor</button>
        </div>
      </div>
    );
  }

  const palette = ['#2563C9', '#0E7C66', '#B45309', '#9333EA', '#DC2626', '#0891B2'];

  return (
    <div className="cdr">
      <header className="cdr__top">
        <button className="cdr__back" onClick={() => navigate(`/draft/${id}`)} title="Back to the full editor"><Ic.Chevron size={16} /> Editor</button>
        <div className="cdr__title">
          <span className="cdr__live"><span className="cdr__dot" /> Live collaboration</span>
          <strong>{title}</strong>
        </div>
        <div className="cdr__right">
          <div className="cdr__peers">
            {peers.slice(0, 6).map((p, i) => (
              <span key={p.name + i} className="cdr__avatar" style={{ background: p.color || palette[i % palette.length] }} title={p.name}>
                {initials(p.name)}
              </span>
            ))}
            {peers.length > 0 && <span className="cdr__peers-label">{peers.length} here</span>}
          </div>
          <span className={`cdr__save cdr__save--${saveState}`}>{saveState === 'saving' ? 'Saving…' : 'Saved'}</span>
        </div>
      </header>

      <div className="cdr__body">
        {!provider || !synced ? (
          <div className="cdr__loading">Connecting you to the shared document…</div>
        ) : (
          <CollabEditor
            ydoc={provider.doc}
            provider={provider}
            synced={synced}
            seedHtml={seedHtml}
            onEditor={onEditor}
          />
        )}
      </div>
    </div>
  );
}
