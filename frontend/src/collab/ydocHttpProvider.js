// Real-time Yjs provider over plain HTTP (polling) — no WebSocket/signaling
// server needed. It syncs a Y.Doc and y-protocols Awareness against the Flask
// endpoints in routes/collab_ydoc.py:
//   GET  /api/collab/ydoc/<sid>/pull?since=N   -> { doc:[b64], awareness:[b64], last }
//   POST /api/collab/ydoc/<sid>/push           <- { doc:[b64], awareness:b64 }
//
// CRDT (Yjs) merges concurrent edits with no data loss, so last-write-wins
// conflicts don't happen. Exposes `.awareness` (for TipTap's CollaborationCaret)
// and a 'synced' event. Latency ~ the poll interval.
import * as Y from 'yjs';
import { Awareness, encodeAwarenessUpdate, applyAwarenessUpdate, removeAwarenessStates } from 'y-protocols/awareness';
import { toBase64, fromBase64 } from 'lib0/buffer';

const API = import.meta.env.VITE_API_BASE_URL || '';

export class HttpYProvider {
  constructor(sid, { doc, pollMs = 1200 } = {}) {
    this.sid = sid;
    this.base = `${API}/api/collab/ydoc/${sid}`;
    this.doc = doc || new Y.Doc();
    this.awareness = new Awareness(this.doc);
    this.synced = false;
    this._since = 0;
    this._pending = [];
    this._stopped = false;
    this._listeners = {};

    // Local document edits -> queue for the server. Skip updates we applied
    // from the server (origin === this) to avoid echoing them back.
    this._onDocUpdate = (update, origin) => {
      if (origin === this || this._stopped) return;
      this._pending.push(toBase64(update));
      this._scheduleFlush();
    };
    this.doc.on('update', this._onDocUpdate);

    // Local presence changes -> push immediately (small, frequent).
    this._onAwareness = (_changes, origin) => {
      if (origin === this || this._stopped) return;
      const states = Array.from(this.awareness.getStates().keys());
      try {
        const u = encodeAwarenessUpdate(this.awareness, states);
        this._postAwareness(toBase64(u));
      } catch { /* ignore */ }
    };
    this.awareness.on('update', this._onAwareness);

    this._init();
    this._timer = setInterval(() => this._pull(), pollMs);
    // Heartbeat presence so a still-but-present editor keeps showing.
    this._hb = setInterval(() => this._onAwareness({ added: [], updated: [], removed: [] }, null), 8000);
  }

  on(ev, fn) { (this._listeners[ev] ||= []).push(fn); }
  _emit(ev, ...a) { (this._listeners[ev] || []).forEach((f) => { try { f(...a); } catch { /* ignore */ } }); }

  async _init() {
    await this._pull(true);
    if (this._stopped) return;
    this.synced = true;
    this._emit('synced', true);
  }

  async _pull() {
    if (this._stopped) return;
    try {
      const res = await fetch(`${this.base}/pull?since=${this._since}`, { credentials: 'include' });
      if (!res.ok) return;
      const data = await res.json();
      this._since = Number.isFinite(data.last) ? data.last : this._since;
      if (data.doc && data.doc.length) {
        this.doc.transact(() => {
          for (const b of data.doc) {
            try { Y.applyUpdate(this.doc, fromBase64(b), this); } catch { /* skip bad update */ }
          }
        }, this);
      }
      if (data.awareness && data.awareness.length) {
        for (const b of data.awareness) {
          try { applyAwarenessUpdate(this.awareness, fromBase64(b), this); } catch { /* ignore */ }
        }
      }
    } catch { /* transient — next poll retries */ }
  }

  _scheduleFlush() {
    clearTimeout(this._flushT);
    this._flushT = setTimeout(() => this._flush(), 350);
  }

  async _flush() {
    if (this._stopped || !this._pending.length) return;
    const batch = this._pending.splice(0);
    try {
      const res = await fetch(`${this.base}/push`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ doc: batch }),
      });
      if (!res.ok) throw new Error(String(res.status));
    } catch {
      this._pending.unshift(...batch); // requeue; next edit/flush retries
    }
  }

  async _postAwareness(b64) {
    if (this._stopped) return;
    try {
      await fetch(`${this.base}/push`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ awareness: b64 }),
      });
    } catch { /* presence is best-effort */ }
  }

  destroy() {
    this._stopped = true;
    clearInterval(this._timer);
    clearInterval(this._hb);
    clearTimeout(this._flushT);
    try { this.doc.off('update', this._onDocUpdate); } catch { /* ignore */ }
    try { this.awareness.off('update', this._onAwareness); } catch { /* ignore */ }
    try { removeAwarenessStates(this.awareness, [this.doc.clientID], 'destroy'); } catch { /* ignore */ }
    try { this.awareness.destroy(); } catch { /* ignore */ }
  }
}
