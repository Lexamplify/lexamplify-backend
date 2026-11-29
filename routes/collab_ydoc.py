"""
routes/collab_ydoc.py — real-time document co-editing transport.

A Yjs CRDT document is synced over plain HTTP (no WebSocket/signaling infra
needed on the shared box): clients POST their local updates and GET updates
after a sequence id. The server stores and forwards opaque base64 update bytes
in order — it never has to understand Yjs.

Access is FIRM-SCOPED: the draft's owner and any active member of the same firm
can open and co-edit it. (Restricted/cross-firm access is denied.)

  GET  /api/collab/ydoc/<sid>/open          title + current HTML to seed the editor
  GET  /api/collab/ydoc/<sid>/pull?since=N  doc + awareness updates after N
  POST /api/collab/ydoc/<sid>/push          append local doc/awareness updates
  POST /api/collab/ydoc/<sid>/save          persist the merged HTML as a draft version
  GET  /api/collab/ydoc/<sid>/peers         who is currently in the room
"""
import os
import json
from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity

from database import db
from models.draft_session import DraftSession, DraftVersion
from models.collab_ydoc import CollabYUpdate

collab_ydoc_bp = Blueprint("collab_ydoc", __name__, url_prefix="/api/collab/ydoc")

_AWARENESS_FRESH = 20   # seconds a presence/awareness update is considered live
_AWARENESS_TTL = 120    # seconds after which awareness rows are pruned


def _uid():
    try:
        return int(get_jwt_identity())
    except (TypeError, ValueError):
        return None


def _firm_of(uid):
    """firm_id of an active membership for this user, via the LPMS store."""
    if not uid:
        return None
    try:
        import sqlite3 as _sq3
        _db = current_app.extensions.get("lpms_db_path") or os.path.join("instance", "database.db")
        c = _sq3.connect(_db)
        c.row_factory = _sq3.Row
        row = c.execute("SELECT firm_id, name FROM lpms_members WHERE user_id = ? AND active = 1 LIMIT 1", (uid,)).fetchone()
        c.close()
        return (row["firm_id"], row["name"]) if row else (None, None)
    except Exception:
        current_app.logger.exception("collab_ydoc firm lookup failed")
        return (None, None)


def _access(sid):
    """(session, can_access, actor_name). Firm-scoped: owner OR same firm."""
    uid = _uid()
    s = DraftSession.query.get(sid)
    if not s or not uid:
        return (s, False, None)
    my_firm, my_name = _firm_of(uid)
    if s.user_id == uid:
        return (s, True, my_name)
    owner_firm, _ = _firm_of(s.user_id)
    ok = bool(my_firm and owner_firm and my_firm == owner_firm)
    return (s, ok, my_name)


def _doc_key(sid):
    return f"draft:{int(sid)}"


@collab_ydoc_bp.route("/<int:sid>/open", methods=["GET"])
@jwt_required()
def open_doc(sid):
    s, ok, name = _access(sid)
    if not s:
        return jsonify({"error": True, "message": "That document was not found."}), 404
    if not ok:
        return jsonify({"error": True, "message": "You don’t have access to this document."}), 403
    v = DraftVersion.query.filter_by(session_id=sid).order_by(DraftVersion.id.desc()).first()
    html = ""
    if v:
        try:
            html = (json.loads(v.document_json) or {}).get("html", "") or ""
        except (ValueError, TypeError):
            html = ""
    return jsonify({"ok": True, "title": s.title or "Untitled draft", "type": s.doc_type,
                    "owner_id": s.user_id, "me": name, "html": html})


@collab_ydoc_bp.route("/<int:sid>/push", methods=["POST"])
@jwt_required()
def push(sid):
    s, ok, _ = _access(sid)
    if not (s and ok):
        return jsonify({"error": True, "message": "No access."}), (404 if not s else 403)
    data = request.get_json(silent=True) or {}
    key = _doc_key(sid)
    uid = _uid()
    rows = []
    for u in (data.get("doc") or []):
        if isinstance(u, str) and u:
            rows.append(CollabYUpdate(doc_key=key, kind=0, payload=u[:1_000_000], author_id=uid))
    aw = data.get("awareness")
    if isinstance(aw, str) and aw:
        rows.append(CollabYUpdate(doc_key=key, kind=1, payload=aw[:200_000], author_id=uid))
    if rows:
        db.session.add_all(rows)
        db.session.commit()
    last = db.session.query(db.func.max(CollabYUpdate.id)).filter_by(doc_key=key).scalar() or 0
    return jsonify({"ok": True, "last": int(last)})


@collab_ydoc_bp.route("/<int:sid>/pull", methods=["GET"])
@jwt_required()
def pull(sid):
    s, ok, _ = _access(sid)
    if not (s and ok):
        return jsonify({"error": True, "message": "No access."}), (404 if not s else 403)
    key = _doc_key(sid)
    try:
        since = int(request.args.get("since", 0))
    except (TypeError, ValueError):
        since = 0

    q = CollabYUpdate.query.filter(CollabYUpdate.doc_key == key, CollabYUpdate.id > since).order_by(CollabYUpdate.id.asc())
    doc, awareness, last = [], [], since
    fresh_after = datetime.utcnow() - timedelta(seconds=_AWARENESS_FRESH)
    for r in q.limit(2000).all():
        last = r.id
        if r.kind == 0:
            doc.append(r.payload)
        elif r.created_at and r.created_at >= fresh_after and r.author_id != _uid():
            awareness.append(r.payload)

    # Best-effort prune of stale awareness rows so the table stays small.
    try:
        cutoff = datetime.utcnow() - timedelta(seconds=_AWARENESS_TTL)
        CollabYUpdate.query.filter(CollabYUpdate.doc_key == key, CollabYUpdate.kind == 1,
                                   CollabYUpdate.created_at < cutoff).delete(synchronize_session=False)
        db.session.commit()
    except Exception:
        db.session.rollback()

    return jsonify({"ok": True, "doc": doc, "awareness": awareness, "last": int(last)})


@collab_ydoc_bp.route("/<int:sid>/save", methods=["POST"])
@jwt_required()
def save(sid):
    s, ok, name = _access(sid)
    if not (s and ok):
        return jsonify({"error": True, "message": "No access."}), (404 if not s else 403)
    data = request.get_json(silent=True) or {}
    html = data.get("html")
    if not isinstance(html, str):
        return jsonify({"error": True, "message": "Nothing to save."}), 400
    # Persist the merged content as a new version under the session owner, with a
    # note crediting who saved it, so collaborative edits land in the draft's
    # normal version history (and the restore / Team Activity flow still works).
    blob = json.dumps({"html": html})
    db.session.add(DraftVersion(session_id=s.id, user_id=s.user_id, facts_hash="",
                                document_json=blob, note=f"Co-edited by {name or 'a teammate'}"))
    s.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify({"ok": True})


@collab_ydoc_bp.route("/<int:sid>/peers", methods=["GET"])
@jwt_required()
def peers(sid):
    """Distinct recent authors (active editors) — a lightweight roster."""
    s, ok, _ = _access(sid)
    if not (s and ok):
        return jsonify({"error": True, "message": "No access."}), (404 if not s else 403)
    key = _doc_key(sid)
    fresh_after = datetime.utcnow() - timedelta(seconds=_AWARENESS_FRESH)
    ids = {r.author_id for r in CollabYUpdate.query
           .filter(CollabYUpdate.doc_key == key, CollabYUpdate.created_at >= fresh_after)
           .with_entities(CollabYUpdate.author_id).all() if r.author_id}
    names = []
    if ids:
        try:
            import sqlite3 as _sq3
            _db = current_app.extensions.get("lpms_db_path") or os.path.join("instance", "database.db")
            c = _sq3.connect(_db)
            c.row_factory = _sq3.Row
            qmarks = ",".join("?" * len(ids))
            for row in c.execute(f"SELECT user_id, name FROM lpms_members WHERE user_id IN ({qmarks})", tuple(ids)).fetchall():
                names.append({"id": row["user_id"], "name": row["name"]})
            c.close()
        except Exception:
            names = [{"id": i, "name": "Teammate"} for i in ids]
    return jsonify({"ok": True, "peers": names})
