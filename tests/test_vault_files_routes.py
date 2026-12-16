"""
Security coverage for the Case Vault file/folder routes in
``routes/vault_files_routes.py`` (blueprint ``/api/vault``).

These were refactored out of ``app.py::create_app`` into a module-level
blueprint; the old ``tests/test_app_vault_patch.py`` (which AST-extracted
them from app.py) was deleted as dead, leaving this security-critical
surface uncovered. This file restores that coverage against the REAL
blueprint.

Why this harness (and not the shared ``real`` fixture from
``tests/test_vault_workspace.py``): that fixture reloads the whole ``app``
module via ``importlib.reload``, and a reload-before-``test_vault_ai_reads`` poisons
that module-scoped sibling. Since this file sorts before it alphabetically,
we instead mount the real blueprint on a throw-away Flask app with its own
SQLite file — mirroring ``tests/conftest.py``'s ``Harness`` — and point the
app module's shared handles at it via monkeypatch (auto-reverted). Nothing
re-implements or mocks away the route logic under test; only the
``team_members`` -> real-``users`` e-mail resolution (which needs
SQLAlchemy/Postgres) is stubbed, with ``team_members.user_id`` seeded
directly instead, exactly as the production resolver would have set it.

What is covered:
  * IDOR: advocate B can never GET/download/delete advocate A's documents
    or folders (cross-tenant isolation), and A's rows survive B's attempts.
  * Sharing: a document shared with a recipient reaches ONLY that recipient
    and does NOT expose its folder neighbours; a view share cannot delete
    but an edit share can; sharing a folder shares its whole subtree (and
    nothing outside it).
  * Legal hold blocks deletion of a held document and of any folder that
    contains a held document.
  * A folder id is never matched/compared against a document id and vice
    versa (no id-space confusion in /api/vault/meta), proven by forcing a
    folder and a document to share the same numeric id.
  * The public-document read exception (user_id IS NULL AND is_public = 1).
  * Every route rejects an unauthenticated caller with 401.
"""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

_PDF = b"%PDF-1.4 fake pdf bytes for a vault download test\n%%EOF"

# Enough of the real schema for the vault file/folder routes to run for real:
# the vault tables, the sharing table, the roster (with the resolved user_id
# column the production e-mail resolver would populate), the Document Hub
# index (so legal hold + the hub-trash predicate are live), the provenance
# hash chain the delete routes append to, and the RAG chunk table the
# best-effort erasure touches.
_SCHEMA = """
CREATE TABLE case_vault (id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, title TEXT, doc_type TEXT, content TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, folder_id INTEGER, smart_title TEXT, tags TEXT, file_blob BLOB, file_format TEXT,
    user_id INTEGER, link_shared BOOLEAN DEFAULT 0, is_public INTEGER NOT NULL DEFAULT 0, workspace_id INTEGER);
CREATE TABLE vault_folders (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, parent_id INTEGER, user_id INTEGER,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, protected BOOLEAN DEFAULT 0, link_shared BOOLEAN DEFAULT 0, workspace_id INTEGER);
CREATE TABLE document_vault_shares (id INTEGER PRIMARY KEY AUTOINCREMENT, node_type TEXT NOT NULL, node_id INTEGER NOT NULL,
    team_member_id INTEGER NOT NULL, permission TEXT NOT NULL DEFAULT 'view', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(node_type, node_id, team_member_id));
CREATE TABLE team_members (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, role TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, user_id INTEGER, workspace_id INTEGER);
CREATE TABLE dms_docs (doc_id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL, store_key TEXT NOT NULL, enc INTEGER NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0, original_name TEXT, group_id INTEGER NOT NULL, legal_hold INTEGER NOT NULL DEFAULT 0, deleted_at TEXT);
CREATE TABLE vault_provenance (id INTEGER PRIMARY KEY AUTOINCREMENT, node_type TEXT NOT NULL, node_id INTEGER, node_name TEXT NOT NULL,
    action TEXT NOT NULL, actor_user_id INTEGER, owner_user_id INTEGER, detail TEXT, content_hash TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE document_chunks (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, case_id INTEGER, document_id INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL, chunk_text TEXT NOT NULL, embedding TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
"""


class _Client:
    """A signed-in caller: a bare JWT identity (the vault's _current_vault_user_id
    is int(get_jwt_identity())), headers-mode token, no CSRF needed."""

    def __init__(self, flask_app, uid):
        from flask_jwt_extended import create_access_token
        self.c = flask_app.test_client()
        self.uid = uid
        with flask_app.app_context():
            tok = create_access_token(identity=str(uid))
        self.headers = {"Authorization": f"Bearer {tok}"}

    def get(self, url):
        return self.c.get(url, headers=self.headers)

    def delete(self, url):
        return self.c.delete(url, headers=self.headers)

    def post(self, url, json=None):
        return self.c.post(url, headers=self.headers, json=json if json is not None else {})


@pytest.fixture
def real(tmp_path, monkeypatch):
    from flask import Flask
    from flask_jwt_extended import JWTManager
    import app as app_module
    from routes.vault_files_routes import vault_files_bp

    db_path = str(tmp_path / "vault.db")
    boot = sqlite3.connect(db_path)
    boot.executescript(_SCHEMA)
    boot.commit()
    boot.close()

    # Point the shared app handles at our throw-away DB (reverted after test).
    monkeypatch.setattr(app_module, "db", app_module._ThreadLocalDB(db_path))
    monkeypatch.setattr(app_module, "DB_PATH", db_path)
    app_module._dms_table_seen[0] = False
    # The real resolver matches team_members.email against the SQLAlchemy
    # `users` table — not available on this bare app. We seed user_id
    # directly, so make the resolver a no-op.
    monkeypatch.setattr(app_module, "_resolve_team_member_user_ids", lambda conn=None: None)
    # DOC_STORAGE default is sqlite, so file_blob bytes round-trip unchanged.
    monkeypatch.delenv("DOC_STORAGE", raising=False)

    flask_app = Flask(__name__)
    flask_app.config.update(JWT_SECRET_KEY="vault-files-routes-test-secret-0123456789ab",
                            JWT_TOKEN_LOCATION=["headers"], TESTING=True, MAX_CONTENT_LENGTH=100 * 1024 * 1024)
    JWTManager(flask_app)
    flask_app.register_blueprint(vault_files_bp)
    yield flask_app, app_module


# ── seeding helpers (direct writes to the throw-away DB the routes read) ──
def _doc(app_module, user_id, title, folder_id=None, is_public=0, blob=_PDF, fmt="pdf", doc_id=None):
    if doc_id is None:
        cur = app_module.db.execute(
            "INSERT INTO case_vault (case_id, title, doc_type, content, folder_id, file_blob, file_format, user_id, is_public) "
            "VALUES (?, ?, 'uploaded', ?, ?, ?, ?, ?, ?)",
            (f"CASE-{title}", title, f"body of {title}", folder_id, blob, fmt, user_id, is_public),
        )
    else:
        cur = app_module.db.execute(
            "INSERT INTO case_vault (id, case_id, title, doc_type, content, folder_id, file_blob, file_format, user_id, is_public) "
            "VALUES (?, ?, ?, 'uploaded', ?, ?, ?, ?, ?, ?)",
            (doc_id, f"CASE-{title}", title, f"body of {title}", folder_id, blob, fmt, user_id, is_public),
        )
    app_module.db.commit()
    return cur.lastrowid


def _folder(app_module, user_id, name, parent_id=None, protected=0):
    cur = app_module.db.execute(
        "INSERT INTO vault_folders (name, parent_id, user_id, protected) VALUES (?, ?, ?, ?)",
        (name, parent_id, user_id, protected),
    )
    app_module.db.commit()
    return cur.lastrowid


def _team_member(app_module, resolved_uid):
    """A roster row already resolved to the recipient's account — the state
    the production e-mail resolver produces, which is what grants a share."""
    cur = app_module.db.execute(
        "INSERT INTO team_members (name, email, role, user_id) VALUES (?, ?, 'member', ?)",
        ("Roster Entry", f"u{resolved_uid}@example.com", resolved_uid),
    )
    app_module.db.commit()
    return cur.lastrowid


def _share(app_module, node_type, node_id, team_member_id, permission="view"):
    app_module.db.execute(
        "INSERT INTO document_vault_shares (node_type, node_id, team_member_id, permission) VALUES (?, ?, ?, ?)",
        (node_type, node_id, team_member_id, permission),
    )
    app_module.db.commit()


def _legal_hold(app_module, doc_id):
    app_module.db.execute("DELETE FROM dms_docs WHERE doc_id = ?", (doc_id,))
    app_module.db.execute(
        "INSERT INTO dms_docs (doc_id, sha256, store_key, group_id, legal_hold) VALUES (?, ?, ?, ?, 1)",
        (doc_id, "0" * 64, f"key-{doc_id}", doc_id),
    )
    app_module.db.commit()


def _exists_doc(app_module, doc_id):
    return app_module.db.execute("SELECT COUNT(*) FROM case_vault WHERE id = ?", (doc_id,)).fetchone()[0] == 1


def _exists_folder(app_module, folder_id):
    return app_module.db.execute("SELECT COUNT(*) FROM vault_folders WHERE id = ?", (folder_id,)).fetchone()[0] == 1


def _meta_ids(client):
    r = client.get("/api/vault/meta")
    assert r.status_code == 200, r.get_json()
    return {d["id"] for d in r.get_json()["documents"]}


def _doc_list_ids(client):
    r = client.get("/api/vault/documents")
    assert r.status_code == 200, r.get_json()
    return {d["id"] for d in r.get_json()["documents"]}


def _folder_ids(client):
    r = client.get("/api/vault/folders")
    assert r.status_code == 200, r.get_json()
    return {f["id"] for f in r.get_json()["flat"]}


# ── IDOR: documents ─────────────────────────────────────────────────────
def test_owner_can_download_and_list_their_own_document(real):
    flask_app, app_module = real
    a = _Client(flask_app, 1)
    did = _doc(app_module, a.uid, "A private memo")

    dl = a.get(f"/api/vault/documents/{did}/download")
    assert dl.status_code == 200 and dl.data == _PDF
    assert did in _doc_list_ids(a) and did in _meta_ids(a)


def test_other_advocate_cannot_download_or_delete_a_document(real):
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)
    did = _doc(app_module, a.uid, "A confidential brief")

    assert b.get(f"/api/vault/documents/{did}/download").status_code == 404
    assert b.delete(f"/api/vault/documents/{did}").status_code == 404
    assert did not in _doc_list_ids(b)
    assert did not in _meta_ids(b)

    # A's document is untouched by B's probing.
    assert _exists_doc(app_module, did)
    assert a.get(f"/api/vault/documents/{did}/download").status_code == 200


def test_vault_routes_require_login(real):
    flask_app, app_module = real
    did = _doc(app_module, 1, "login gate doc")
    fid = _folder(app_module, 1, "login gate folder")
    anon = flask_app.test_client()
    assert anon.get("/api/vault/documents").status_code == 401
    assert anon.get("/api/vault/meta").status_code == 401
    assert anon.get("/api/vault/folders").status_code == 401
    assert anon.get(f"/api/vault/documents/{did}/download").status_code == 401
    assert anon.delete(f"/api/vault/documents/{did}").status_code == 401
    assert anon.delete(f"/api/vault/folders/{fid}").status_code == 401


# ── IDOR: folders ───────────────────────────────────────────────────────
def test_other_advocate_cannot_delete_or_see_a_folder(real):
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)
    fid = _folder(app_module, a.uid, "A matters")
    inner = _doc(app_module, a.uid, "A doc in folder", folder_id=fid)

    assert b.delete(f"/api/vault/folders/{fid}").status_code == 404
    assert fid not in _folder_ids(b)
    assert _exists_folder(app_module, fid) and _exists_doc(app_module, inner)


def test_owner_can_delete_own_folder_and_it_cascades_to_contents(real):
    flask_app, app_module = real
    a = _Client(flask_app, 1)
    fid = _folder(app_module, a.uid, "Disposable")
    sub = _folder(app_module, a.uid, "Sub", parent_id=fid)
    d1 = _doc(app_module, a.uid, "top doc", folder_id=fid)
    d2 = _doc(app_module, a.uid, "nested doc", folder_id=sub)

    r = a.delete(f"/api/vault/folders/{fid}")
    assert r.status_code == 200, r.get_json()
    assert not _exists_folder(app_module, fid) and not _exists_folder(app_module, sub)
    assert not _exists_doc(app_module, d1) and not _exists_doc(app_module, d2)


def test_protected_blueprint_folder_cannot_be_deleted(real):
    flask_app, app_module = real
    a = _Client(flask_app, 1)
    fid = _folder(app_module, a.uid, "01 · Pleadings & Drafts", protected=1)
    r = a.delete(f"/api/vault/folders/{fid}")
    assert r.status_code == 403
    assert _exists_folder(app_module, fid)


# ── Sharing ─────────────────────────────────────────────────────────────
def test_document_share_reaches_only_the_recipient_and_not_neighbours(real):
    flask_app, app_module = real
    a, b, c = _Client(flask_app, 1), _Client(flask_app, 2), _Client(flask_app, 3)

    folder = _folder(app_module, a.uid, "A bundle")
    shared = _doc(app_module, a.uid, "shared with B", folder_id=folder)
    neighbour = _doc(app_module, a.uid, "neighbour not shared", folder_id=folder)

    member_b = _team_member(app_module, b.uid)
    _share(app_module, "document", shared, member_b, "view")

    # B (the recipient) can open the shared document...
    assert b.get(f"/api/vault/documents/{shared}/download").status_code == 200
    assert shared in _meta_ids(b)
    # ...but not its folder neighbour (sharing one doc must not expose the rest).
    assert b.get(f"/api/vault/documents/{neighbour}/download").status_code == 404
    assert neighbour not in _meta_ids(b)

    # C, who is not a share recipient, sees nothing.
    assert c.get(f"/api/vault/documents/{shared}/download").status_code == 404
    assert shared not in _meta_ids(c)


def test_view_share_cannot_delete_but_edit_share_can(real):
    flask_app, app_module = real
    a, b, c = _Client(flask_app, 1), _Client(flask_app, 2), _Client(flask_app, 3)

    view_doc = _doc(app_module, a.uid, "view only")
    edit_doc = _doc(app_module, a.uid, "editable")
    _share(app_module, "document", view_doc, _team_member(app_module, b.uid), "view")
    _share(app_module, "document", edit_doc, _team_member(app_module, c.uid), "edit")

    # view permission: readable, but delete (requires edit) is refused and the row survives
    assert b.get(f"/api/vault/documents/{view_doc}/download").status_code == 200
    assert b.delete(f"/api/vault/documents/{view_doc}").status_code == 404
    assert _exists_doc(app_module, view_doc)

    # edit permission: delete succeeds and the row is gone
    assert c.delete(f"/api/vault/documents/{edit_doc}").status_code == 200
    assert not _exists_doc(app_module, edit_doc)


def test_folder_share_covers_the_whole_subtree_but_nothing_outside_it(real):
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)

    shared_root = _folder(app_module, a.uid, "Shared root")
    sub = _folder(app_module, a.uid, "Shared sub", parent_id=shared_root)
    other = _folder(app_module, a.uid, "Unshared sibling")

    doc_root = _doc(app_module, a.uid, "in shared root", folder_id=shared_root)
    doc_sub = _doc(app_module, a.uid, "in shared sub", folder_id=sub)
    doc_other = _doc(app_module, a.uid, "in unshared sibling", folder_id=other)

    _share(app_module, "folder", shared_root, _team_member(app_module, b.uid), "view")

    # whole subtree reachable
    assert b.get(f"/api/vault/documents/{doc_root}/download").status_code == 200
    assert b.get(f"/api/vault/documents/{doc_sub}/download").status_code == 200
    meta_b = _meta_ids(b)
    assert {doc_root, doc_sub} <= meta_b
    assert {shared_root, sub} <= _folder_ids(b)

    # the unshared sibling folder and its document stay invisible
    assert b.get(f"/api/vault/documents/{doc_other}/download").status_code == 404
    assert doc_other not in meta_b
    assert other not in _folder_ids(b)


# ── Legal hold ──────────────────────────────────────────────────────────
def test_legal_hold_blocks_document_delete(real):
    flask_app, app_module = real
    a = _Client(flask_app, 1)
    did = _doc(app_module, a.uid, "under hold")
    _legal_hold(app_module, did)

    r = a.delete(f"/api/vault/documents/{did}")
    assert r.status_code == 409
    assert "legal hold" in (r.get_json().get("message") or "").lower()
    assert _exists_doc(app_module, did)


def test_legal_hold_inside_a_folder_blocks_the_folder_delete(real):
    flask_app, app_module = real
    a = _Client(flask_app, 1)
    fid = _folder(app_module, a.uid, "has a held doc")
    held = _doc(app_module, a.uid, "held child", folder_id=fid)
    free = _doc(app_module, a.uid, "free child", folder_id=fid)
    _legal_hold(app_module, held)

    r = a.delete(f"/api/vault/folders/{fid}")
    assert r.status_code == 409
    # nothing in the subtree was deleted
    assert _exists_folder(app_module, fid)
    assert _exists_doc(app_module, held) and _exists_doc(app_module, free)


# ── id-space confusion (a folder id must never be read as a document id) ─
def test_a_folder_id_is_never_matched_as_a_document_id(real):
    """Share a FOLDER whose numeric id also happens to be a DOCUMENT id.
    The folder share must expose that folder's contents but never the
    unrelated document that merely shares the number."""
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)

    fid = _folder(app_module, a.uid, "collision folder")
    # a standalone root document whose id == the folder id
    collide_doc = _doc(app_module, a.uid, "same-number doc at root", folder_id=None, doc_id=fid)
    assert collide_doc == fid
    content_doc = _doc(app_module, a.uid, "legit folder content", folder_id=fid)

    _share(app_module, "folder", fid, _team_member(app_module, b.uid), "view")

    meta_b = _meta_ids(b)
    # folder content is shared (correct); the number-colliding document is NOT.
    assert content_doc in meta_b
    assert collide_doc not in meta_b
    assert b.get(f"/api/vault/documents/{collide_doc}/download").status_code == 404
    assert b.get(f"/api/vault/documents/{content_doc}/download").status_code == 200


def test_a_document_id_is_never_matched_as_a_folder_id(real):
    """The converse: share a DOCUMENT whose id also happens to be a folder
    id. Only that document may be exposed, never the folder's contents."""
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)

    fid = _folder(app_module, a.uid, "folder sharing a number")
    shared_doc = _doc(app_module, a.uid, "the shared document", folder_id=None, doc_id=fid)
    assert shared_doc == fid
    folder_content = _doc(app_module, a.uid, "content that must stay private", folder_id=fid)

    _share(app_module, "document", shared_doc, _team_member(app_module, b.uid), "view")

    meta_b = _meta_ids(b)
    assert shared_doc in meta_b
    assert folder_content not in meta_b
    assert b.get(f"/api/vault/documents/{shared_doc}/download").status_code == 200
    assert b.get(f"/api/vault/documents/{folder_content}/download").status_code == 404


# ── public-document read exception ──────────────────────────────────────
def test_public_document_is_readable_but_unowned_private_is_not(real):
    flask_app, app_module = real
    reader = _Client(flask_app, 1)
    public = _doc(app_module, None, "Supreme Court judgment", is_public=1)
    private_unowned = _doc(app_module, None, "legacy private note", is_public=0)

    assert reader.get(f"/api/vault/documents/{public}/download").status_code == 200
    assert reader.get(f"/api/vault/documents/{private_unowned}/download").status_code == 404
    # a public document is still not deletable by a non-owner
    assert reader.delete(f"/api/vault/documents/{public}").status_code == 404
    assert _exists_doc(app_module, public)
