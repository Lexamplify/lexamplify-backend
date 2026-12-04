"""
Tests for the DPDP right-to-erasure endpoint (routes/erasure_routes.py).

POST /api/admin/erase-subject is admin-only and DESTRUCTIVE, so the guards that
matter are: (1) it is unreachable without admin, and (2) its two-key safety gate
can never delete unless BOTH dry_run==false AND confirm==str(user_id) are
supplied (and, for an admin target, confirm_admin==true). These tests mount the
REAL app (full create_app on throwaway sqlite, real JWT auth, real User model)
and exercise the endpoint end-to-end.

The `_is_false` unit tests pin the fail-safe parser directly: anything that is
not unambiguously boolean-false must degrade to a dry run.
"""
import importlib
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

from tests.test_vault_workspace import (  # noqa: E402
    Browser,
    fresh_allowances as _fresh_allowances,
)

pytest_plugins = ("tests.test_vault_workspace",)
_ = (_fresh_allowances,)

ERASE = "/api/admin/erase-subject"


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    """Erasure-specific app that overrides the shared vault `real` fixture.

    The erasure endpoint anonymizes the user row with a RAW `UPDATE users` against
    `utils.access._conn()` (which resolves to instance/database.db) and its
    firm_owned cascade reads `workspaces` the same way. The shared vault fixture
    gives SQLAlchemy its OWN file (users.db) separate from instance/database.db, so
    the two only stay in sync on the FIRST create_app in a process — any other
    app-building test running first left the second build's instance/database.db
    without `workspaces` (and desynced the users row), which made these two
    destructive real-run tests fail purely on collection order (they were green in
    CI only because this module sorted alphabetically first among app builders).

    Fix: point DATABASE_URL at the SAME instance/database.db that `lpms_db_path`
    resolves to, so there is ONE sqlite DB for both — matching production (a single
    Postgres). That makes these tests order-independent. Otherwise identical to the
    shared `real` fixture.
    """
    tmp = tmp_path_factory.mktemp("real_erasure")
    os.makedirs(tmp / "instance", exist_ok=True)
    mp = pytest.MonkeyPatch()
    old_cwd = os.getcwd()
    os.chdir(tmp)
    mp.setenv("JWT_SECRET_KEY", "test-secret-key-for-the-erasure-endpoint-tests")
    mp.setenv("GROQ_API_KEY", "dummy")
    # ONE file for SQLAlchemy models AND the raw lpms _conn() store:
    mp.setenv("DATABASE_URL", f"sqlite:///{tmp}/instance/database.db")
    mp.setenv("DMS_STORAGE_DIR", str(tmp / "files"))
    mp.setenv("DMS_WORKERS", "1")
    mp.setenv("DMS_RATE_LIMIT", "5000 per minute")
    mp.setenv("LPMS_RATE_LIMIT", "5000 per minute")
    mp.setenv("LPMS_SCHEDULER", "0")
    import app as app_module
    importlib.reload(app_module)
    flask_app = app_module.create_app()
    flask_app.config.update(TESTING=True)
    import utils.ai_helper as ai
    mp.setattr(ai, "ask_groq", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no network in tests")))
    yield flask_app, app_module
    try:
        if getattr(app_module, "_DMS_BP", None) is not None:
            app_module._DMS_BP.worker.stop(timeout=10)
    finally:
        os.chdir(old_cwd)
        mp.undo()


# ── unit: the fail-safe dry_run parser ──────────────────────────────────────────
@pytest.mark.parametrize("val", [False, "false", "False", "FALSE", " false ", "0", "no", "off", 0])
def test_is_false_recognizes_only_unambiguous_false(val):
    from routes.erasure_routes import _is_false
    assert _is_false(val) is True


@pytest.mark.parametrize("val", [None, True, "true", "yes", "on", 1, "1", "", "maybe", 2, [], {}])
def test_is_false_treats_everything_else_as_dry_run(val):
    """A missing / truthy / unexpected dry_run must NOT count as false -> dry run."""
    from routes.erasure_routes import _is_false
    assert _is_false(val) is False


# ── auth gate ───────────────────────────────────────────────────────────────────
def test_unsigned_request_is_rejected(real):
    flask_app, _ = real
    r = flask_app.test_client().post(ERASE, json={"user_id": 1})
    assert r.status_code == 401


def test_non_admin_is_forbidden(real, monkeypatch):
    flask_app, _ = real
    monkeypatch.setenv("ADMIN_EMAILS", "")  # nobody is admin
    user = Browser(flask_app, name="Ordinary Advocate")
    r = user.send("post", ERASE, json={"user_id": user.uid})
    assert r.status_code == 403


# ── two-key safety gate ──────────────────────────────────────────────────────────
def _admin(flask_app, monkeypatch):
    a = Browser(flask_app, name="Platform Admin")
    monkeypatch.setenv("ADMIN_EMAILS", a.email)
    return a


def test_default_is_dry_run_and_deletes_nothing(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    victim = Browser(flask_app, name="Erase Victim A")

    r = admin.send("post", ERASE, json={"user_id": victim.uid})  # no dry_run key
    assert r.status_code == 200
    body = r.get_json()
    assert body["mode"] == "dry_run"
    assert body["totals"]["rows_deleted"] == 0
    assert body["totals"]["rows_anonymized"] == 0
    assert body["audited"] is False
    # the subject is still resolvable under their ORIGINAL email (nothing tombstoned)
    assert body["subject"]["email"] == victim.email


def test_dry_run_false_without_confirm_degrades_to_dry_run(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    victim = Browser(flask_app, name="Erase Victim B")

    # dry_run=false but no confirm, and a MISMATCHED confirm -> both must stay safe
    for payload in (
        {"user_id": victim.uid, "dry_run": False},
        {"user_id": victim.uid, "dry_run": False, "confirm": str(victim.uid + 999)},
    ):
        r = admin.send("post", ERASE, json=payload)
        assert r.status_code == 200
        body = r.get_json()
        assert body["mode"] == "dry_run", payload
        assert body["totals"]["rows_deleted"] == 0, payload
        assert any("confirm" in n.lower() for n in body["notes"]), payload
    # still resolvable under the original email
    chk = admin.send("post", ERASE, json={"user_id": victim.uid}).get_json()
    assert chk["subject"]["email"] == victim.email


def test_real_run_requires_matching_confirm_and_tombstones(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    victim = Browser(flask_app, name="Erase Victim C")

    r = admin.send("post", ERASE, json={
        "user_id": victim.uid, "dry_run": False, "confirm": str(victim.uid),
    })
    assert r.status_code == 200
    body = r.get_json()
    assert body["mode"] == "executed"
    assert body["subject"]["account"]["op"] == "anonymized"
    assert body["audited"] is True

    # PROVE persistence: a fresh dry run now resolves the tombstoned email.
    after = admin.send("post", ERASE, json={"user_id": victim.uid}).get_json()
    assert after["subject"]["email"] == f"erased+{victim.uid}@deleted.invalid"


def test_admin_target_needs_confirm_admin_even_with_confirm(real, monkeypatch):
    flask_app, _ = real
    # Two admins: the actor, and the target (both on the allowlist).
    actor = Browser(flask_app, name="Admin Actor")
    target = Browser(flask_app, name="Admin Target")
    monkeypatch.setenv("ADMIN_EMAILS", f"{actor.email}, {target.email}")

    # Correct confirm, dry_run=false, but NO confirm_admin -> degrade to dry run.
    r = actor.send("post", ERASE, json={
        "user_id": target.uid, "dry_run": False, "confirm": str(target.uid),
    })
    assert r.status_code == 200
    body = r.get_json()
    assert body["mode"] == "dry_run"
    assert body["totals"]["rows_deleted"] == 0
    assert any("confirm_admin" in n for n in body["notes"])
    # target still under original email
    chk = actor.send("post", ERASE, json={"user_id": target.uid}).get_json()
    assert chk["subject"]["email"] == target.email


def test_bad_user_id_and_scope_are_rejected(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    assert admin.send("post", ERASE, json={"user_id": "not-an-int"}).status_code == 400
    victim = Browser(flask_app, name="Scope Victim")
    assert admin.send("post", ERASE, json={"user_id": victim.uid, "scope": "everything"}).status_code == 400


# ── firm_owned cascade (the most destructive path) ──────────────────────────────
def _seed_firm(conn, owner_uid, tag):
    """Seed a firm owned by owner_uid with one workspace, one firm-scoped case and
    one workspace-scoped client. Returns (firm_id, workspace_id)."""
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO lpms_firms (name, owner_user_id, settings, created_at) VALUES (?, ?, ?, ?)",
        (f"Firm {tag}", owner_uid, "{}", "2026-01-01T00:00:00"),
    )
    firm_id = cur.lastrowid
    cur.execute(
        "INSERT INTO workspaces (firm_id, name, status, created_by) VALUES (?, ?, ?, ?)",
        (firm_id, f"WS {tag}", "active", owner_uid),
    )
    ws_id = cur.lastrowid
    cur.execute(
        "INSERT INTO lpms_cases (firm_id, case_no, case_key, court, title, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (firm_id, f"C-{tag}", f"key-{tag}", "High Court", f"Case {tag}", "2026-01-01", "2026-01-01"),
    )
    cur.execute("INSERT INTO clients (name, workspace_id) VALUES (?, ?)", (f"Client {tag}", ws_id))
    conn.commit()
    return firm_id, ws_id


def test_firm_owned_erasure_cascades_only_the_victims_firms(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    victim = Browser(flask_app, name="Firm Owner Victim")
    bystander = Browser(flask_app, name="Other Firm Owner")

    import utils.access as _access

    def _counts(firm_id, ws_id):
        """(cases, clients, firm_row, ws_row) for a firm/workspace via the SAME
        connection the endpoint uses, so the assertions reflect real DB state."""
        with flask_app.app_context():
            c = _access._conn()
            try:
                cases = c.execute("SELECT COUNT(*) FROM lpms_cases WHERE firm_id=?", (firm_id,)).fetchone()[0]
                clients = c.execute("SELECT COUNT(*) FROM clients WHERE workspace_id=?", (ws_id,)).fetchone()[0]
                firm = c.execute("SELECT COUNT(*) FROM lpms_firms WHERE id=?", (firm_id,)).fetchone()[0]
                ws = c.execute("SELECT COUNT(*) FROM workspaces WHERE id=?", (ws_id,)).fetchone()[0]
                return (cases, clients, firm, ws)
            finally:
                c.close()

    with flask_app.app_context():
        conn = _access._conn()
        try:
            vf, vw = _seed_firm(conn, victim.uid, f"V{victim.uid}")
            bf, bw = _seed_firm(conn, bystander.uid, f"B{bystander.uid}")
        finally:
            conn.close()

    # sanity: both firms fully seeded
    assert _counts(vf, vw) == (1, 1, 1, 1)
    assert _counts(bf, bw) == (1, 1, 1, 1)

    # DRY RUN: the plan names only the victim's firm/workspace and counts their rows,
    # and deletes NOTHING (both firms intact after).
    r = admin.send("post", ERASE, json={"user_id": victim.uid, "scope": "firm_owned"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["mode"] == "dry_run"
    # The victim also owns an auto-bootstrapped firm from registration, so the plan
    # covers >= our seeded firm; assert membership, not exact equality — and that the
    # bystander's firm/workspace are NEVER in the victim's plan (scoping).
    owned_firms = body["firm_owned"]["owned_firm_ids"]
    owned_ws = body["firm_owned"]["owned_workspace_ids"]
    assert vf in owned_firms and bf not in owned_firms
    assert vw in owned_ws and bw not in owned_ws
    assert body["totals"]["rows_would_delete"] >= 2  # at least the case + the client
    assert _counts(vf, vw) == (1, 1, 1, 1)
    assert _counts(bf, bw) == (1, 1, 1, 1)

    # REAL RUN: the victim's firm + workspace + case + client cascade away,
    # the bystander's identical data is untouched (scoping is correct).
    r2 = admin.send("post", ERASE, json={
        "user_id": victim.uid, "scope": "firm_owned", "dry_run": False, "confirm": str(victim.uid),
    })
    assert r2.status_code == 200
    assert r2.get_json()["mode"] == "executed"
    assert _counts(vf, vw) == (0, 0, 0, 0), "firm_owned real run did not fully cascade the victim's firm"
    assert _counts(bf, bw) == (1, 1, 1, 1), "firm_owned erasure leaked into another owner's firm"
