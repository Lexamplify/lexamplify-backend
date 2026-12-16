"""Integration tests for routes/collab_ydoc.py — the real-time co-editing transport.

Mounts the REAL blueprint on a throw-away Flask app with real JWT auth, the real
SQLAlchemy models (DraftSession, DraftVersion, CollabYUpdate) on an in-memory DB,
and a throw-away lpms_members SQLite that app.extensions["lpms_db_path"] points at.

The server forwards opaque base64 update bytes — it never parses Yjs — so the
tests push arbitrary base64 and assert the relay + firm-scoped ACL behave:
  * owner and same-firm teammate both open/push/pull the same doc
  * a teammate pulls exactly the updates another member pushed (ordered, >since)
  * a different-firm user is 403'd on every endpoint
  * save() lands a new DraftVersion crediting the actor
"""
import base64
import json
import os
import sqlite3

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token


def _b64(s: bytes) -> str:
    return base64.b64encode(s).decode()


@pytest.fixture
def ydoc_app(tmp_path):
    from database import db
    from models.user import User  # noqa: F401 — registers the `users` table so FKs resolve
    from models.draft_session import DraftSession, DraftVersion  # noqa: F401
    from models.collab_ydoc import CollabYUpdate  # noqa: F401
    from routes.collab_ydoc import collab_ydoc_bp

    # lpms store: users 10 & 20 in firm 1; user 30 in firm 2 (outsider).
    lpms = tmp_path / "lpms.db"
    c = sqlite3.connect(str(lpms))
    c.executescript(
        "CREATE TABLE lpms_members (id INTEGER PRIMARY KEY, firm_id INTEGER, user_id INTEGER, "
        "role TEXT, active INTEGER DEFAULT 1, name TEXT);"
    )
    c.executemany(
        "INSERT INTO lpms_members (id, firm_id, user_id, role, active, name) VALUES (?,?,?,?,?,?)",
        [(1, 1, 10, "advocate", 1, "Owner O"),
         (2, 1, 20, "junior", 1, "Teammate T"),
         (3, 2, 30, "advocate", 1, "Outsider X")],
    )
    c.commit()
    c.close()

    app = Flask("test-ydoc")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite://",  # shared in-memory for this app
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256",
        JWT_TOKEN_LOCATION=["headers"],
        TESTING=True,
    )
    # One connection for the in-memory DB so every request sees the same data.
    from sqlalchemy.pool import StaticPool
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    JWTManager(app)
    db.init_app(app)
    app.register_blueprint(collab_ydoc_bp)
    app.extensions["lpms_db_path"] = str(lpms)

    with app.app_context():
        db.create_all()
        # Draft owned by user 10, with one seed version.
        s = DraftSession(user_id=10, doc_type="notice", title="Legal notice", facts_json="{}")
        db.session.add(s)
        db.session.commit()
        db.session.add(DraftVersion(session_id=s.id, user_id=10, facts_hash="",
                                    document_json=json.dumps({"html": "<p>Seed body</p>"})))
        db.session.commit()
        sid = s.id

    app._sid = sid
    return app


def _hdr(app, uid):
    with app.app_context():
        return {"Authorization": f"Bearer {create_access_token(identity=str(uid))}"}


def test_owner_opens_and_sees_seed_html(ydoc_app):
    cl = ydoc_app.test_client()
    r = cl.get(f"/api/collab/ydoc/{ydoc_app._sid}/open", headers=_hdr(ydoc_app, 10))
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["title"] == "Legal notice"
    assert d["owner_id"] == 10
    assert "Seed body" in d["html"]


def test_teammate_opens_same_doc(ydoc_app):
    cl = ydoc_app.test_client()
    r = cl.get(f"/api/collab/ydoc/{ydoc_app._sid}/open", headers=_hdr(ydoc_app, 20))
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["me"] == "Teammate T"


def test_outsider_is_forbidden_everywhere(ydoc_app):
    cl = ydoc_app.test_client()
    sid = ydoc_app._sid
    h = _hdr(ydoc_app, 30)
    assert cl.get(f"/api/collab/ydoc/{sid}/open", headers=h).status_code == 403
    assert cl.get(f"/api/collab/ydoc/{sid}/pull", headers=h).status_code == 403
    assert cl.post(f"/api/collab/ydoc/{sid}/push", headers=h, json={"doc": [_b64(b"x")]}).status_code == 403
    assert cl.post(f"/api/collab/ydoc/{sid}/save", headers=h, json={"html": "<p>hi</p>"}).status_code == 403


def test_push_then_teammate_pulls_updates_in_order(ydoc_app):
    """The core relay: owner pushes two opaque updates, teammate pulls them back
    in order after since=0, and a follow-up pull with the returned cursor is empty."""
    cl = ydoc_app.test_client()
    sid = ydoc_app._sid
    u1, u2 = _b64(b"\x01update-one"), _b64(b"\x02update-two")

    r = cl.post(f"/api/collab/ydoc/{sid}/push", headers=_hdr(ydoc_app, 10), json={"doc": [u1, u2]})
    assert r.status_code == 200, r.get_json()
    last = r.get_json()["last"]
    assert last > 0

    r = cl.get(f"/api/collab/ydoc/{sid}/pull?since=0", headers=_hdr(ydoc_app, 20))
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["doc"] == [u1, u2]          # opaque bytes preserved, in push order
    assert d["last"] == last

    # Nothing new after the cursor.
    r2 = cl.get(f"/api/collab/ydoc/{sid}/pull?since={last}", headers=_hdr(ydoc_app, 20))
    assert r2.get_json()["doc"] == []


def test_save_creates_credited_draft_version(ydoc_app):
    from database import db
    from models.draft_session import DraftVersion
    cl = ydoc_app.test_client()
    sid = ydoc_app._sid

    r = cl.post(f"/api/collab/ydoc/{sid}/save", headers=_hdr(ydoc_app, 20),
                json={"html": "<p>Co-edited body</p>"})
    assert r.status_code == 200, r.get_json()

    with ydoc_app.app_context():
        v = DraftVersion.query.filter_by(session_id=sid).order_by(DraftVersion.id.desc()).first()
        assert "Co-edited body" in v.document_json
        assert v.user_id == 10                    # persisted under the session owner
        assert v.note == "Co-edited by Teammate T"  # credits who saved it


def test_awareness_is_not_echoed_to_its_author(ydoc_app):
    """Awareness pushed by a user must not come back to that same user (it would
    fight their own local presence); a teammate does receive it while fresh."""
    cl = ydoc_app.test_client()
    sid = ydoc_app._sid
    aw = _b64(b"presence-owner")
    cl.post(f"/api/collab/ydoc/{sid}/push", headers=_hdr(ydoc_app, 10), json={"awareness": aw})

    mine = cl.get(f"/api/collab/ydoc/{sid}/pull?since=0", headers=_hdr(ydoc_app, 10)).get_json()
    assert aw not in mine["awareness"]

    theirs = cl.get(f"/api/collab/ydoc/{sid}/pull?since=0", headers=_hdr(ydoc_app, 20)).get_json()
    assert aw in theirs["awareness"]
