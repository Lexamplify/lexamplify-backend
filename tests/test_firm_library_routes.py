"""
Security coverage for ``routes/firm_library_routes.py`` (blueprint
``/api/firm-library``), restored after the AST-based
``tests/test_app_vault_patch.py`` was deleted as dead.

Focus (per the route docstrings — these used to be open to anyone and
leaked every user's saved documents):
  * GET  /api/firm-library and POST /api/firm-library both require a login.
  * GET is user-scoped: a caller sees their OWN entries plus public rows
    (user_id = ? OR is_public = 1), never another advocate's private entry.
  * POST creates an entry that belongs to the creator and shows up only in
    the creator's listing, with the documented validation (title + html).

Mounted on a throw-away Flask app with its own SQLite file (mirroring
``tests/conftest.py``'s ``Harness``) rather than the shared ``real``
fixture, which reloads the whole app module via ``importlib.reload`` and would
poison the module-scoped sibling ``tests/test_vault_ai_reads.py`` that
sorts after this file. See the longer note in
``tests/test_vault_files_routes.py``.
"""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

_SCHEMA = """
CREATE TABLE case_vault (id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, title TEXT, doc_type TEXT, content TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, folder_id INTEGER, smart_title TEXT, tags TEXT, file_blob BLOB, file_format TEXT,
    user_id INTEGER, link_shared BOOLEAN DEFAULT 0, is_public INTEGER NOT NULL DEFAULT 0, workspace_id INTEGER);
"""


class _Client:
    def __init__(self, flask_app, uid):
        from flask_jwt_extended import create_access_token
        self.c = flask_app.test_client()
        self.uid = uid
        with flask_app.app_context():
            tok = create_access_token(identity=str(uid))
        self.headers = {"Authorization": f"Bearer {tok}"}

    def get(self, url):
        return self.c.get(url, headers=self.headers)

    def post(self, url, json=None):
        return self.c.post(url, headers=self.headers, json=json if json is not None else {})


@pytest.fixture
def real(tmp_path, monkeypatch):
    from flask import Flask
    from flask_jwt_extended import JWTManager
    import app as app_module
    from routes.firm_library_routes import firm_library_bp

    db_path = str(tmp_path / "vault.db")
    boot = sqlite3.connect(db_path)
    boot.executescript(_SCHEMA)
    boot.commit()
    boot.close()

    monkeypatch.setattr(app_module, "db", app_module._ThreadLocalDB(db_path))
    monkeypatch.setattr(app_module, "DB_PATH", db_path)
    app_module._dms_table_seen[0] = False

    flask_app = Flask(__name__)
    flask_app.config.update(JWT_SECRET_KEY="firm-library-routes-test-secret-0123456789ab",
                            JWT_TOKEN_LOCATION=["headers"], TESTING=True)
    JWTManager(flask_app)
    flask_app.register_blueprint(firm_library_bp)
    yield flask_app, app_module


def _public_row(app_module, title):
    """An unowned public judgment: user_id NULL, is_public = 1."""
    cur = app_module.db.execute(
        "INSERT INTO case_vault (case_id, title, doc_type, content, user_id, is_public) "
        "VALUES (?, ?, 'Judgment', ?, NULL, 1)",
        (f"CASE-{title}", title, f"body of {title}"),
    )
    app_module.db.commit()
    return cur.lastrowid


def _titles(client):
    r = client.get("/api/firm-library")
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert isinstance(body, list), body
    return [d["title"] for d in body]


def _ids(client):
    r = client.get("/api/firm-library")
    assert r.status_code == 200, r.get_json()
    return {d["id"] for d in r.get_json()}


def test_get_and_create_require_login(real):
    flask_app, app_module = real
    anon = flask_app.test_client()
    assert anon.get("/api/firm-library").status_code == 401
    assert anon.post("/api/firm-library", json={"title": "x", "html": "<p>x</p>"}).status_code == 401


def test_create_entry_belongs_to_creator_and_is_not_visible_to_others(real):
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)

    r = a.post("/api/firm-library", {"title": "A's reusable notice", "html": "<p>Dear Sir</p>", "category": "Notice"})
    assert r.status_code == 201, r.get_json()
    new_id = r.get_json()["id"]

    # The creator sees it; another advocate does not.
    assert new_id in _ids(a)
    assert any("A's reusable notice" in t for t in _titles(a))
    assert new_id not in _ids(b)
    assert all("A's reusable notice" not in t for t in _titles(b))


def test_get_is_user_scoped_plus_public_rows(real):
    flask_app, app_module = real
    a, b = _Client(flask_app, 1), _Client(flask_app, 2)

    a.post("/api/firm-library", {"title": "A private precedent", "html": "<p>a</p>"})
    b.post("/api/firm-library", {"title": "B private precedent", "html": "<p>b</p>"})
    _public_row(app_module, "Shared public judgment")

    a_titles = _titles(a)
    assert any("A private precedent" in t for t in a_titles)
    assert any("Shared public judgment" in t for t in a_titles)
    assert all("B private precedent" not in t for t in a_titles)

    b_titles = _titles(b)
    assert any("B private precedent" in t for t in b_titles)
    assert any("Shared public judgment" in t for t in b_titles)
    assert all("A private precedent" not in t for t in b_titles)


def test_create_validates_title_and_html(real):
    flask_app, app_module = real
    a = _Client(flask_app, 1)
    assert a.post("/api/firm-library", {"title": "", "html": "<p>x</p>"}).status_code == 400
    assert a.post("/api/firm-library", {"title": "has title", "html": "   "}).status_code == 400
    assert a.post("/api/firm-library", {"title": "ok", "html": "<p>real</p>"}).status_code == 201
