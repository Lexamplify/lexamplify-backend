"""Append-only log of Yjs updates for real-time document co-editing.

Each collaborative document ("draft:<session_id>") accumulates CRDT updates
here. Clients pull updates after a sequence id and push their local ones; the
server never has to understand Yjs — it just stores and forwards the bytes
(base64) in order. `kind` separates durable document updates (0) from ephemeral
presence/awareness updates (1), which are pruned by age.
"""
from datetime import datetime

from database import db


class CollabYUpdate(db.Model):
    __tablename__ = "collab_ydoc_updates"

    id         = db.Column(db.Integer, primary_key=True)
    doc_key    = db.Column(db.String(64), nullable=False, index=True)   # e.g. "draft:123"
    kind       = db.Column(db.Integer, nullable=False, default=0)        # 0 = doc, 1 = awareness
    payload    = db.Column(db.Text, nullable=False)                      # base64 update bytes
    author_id  = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
