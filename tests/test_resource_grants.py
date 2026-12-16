"""Per-resource grant layer — the "granular access" override in utils.access.

These tests pin the three things that make the grant layer safe to ship:

1. **Additive.** With zero grants, can_access behaves exactly as before — a firm
   member who is not the owner and not on the team cannot reach a matter.
2. **Widens only the right actions.** A 'view' grant confers VIEW only; an 'edit'
   grant confers VIEW + EDIT; neither ever confers DELETE/SHARE.
3. **Can never cross a firm, and dies with membership.** A grant is honoured only
   while the grantee is an ACTIVE member of the firm that issued it — a
   cross-firm grant, a deactivated member, a revoked grant, or the kill switch
   all fall back to deny.

The MATTER resource type is used because its role/ownership check (_can_matter)
is owner+team only and touches no firm table, so the grant override is the sole
thing under test. Fixture mirrors the production resolver (current_app
.extensions['lpms_db_path']) exactly like tests/test_collab_access.py.
"""
import sqlite3

import pytest
from flask import Flask


@pytest.fixture
def app_with_db(tmp_path, monkeypatch):
    monkeypatch.setenv("RESOURCE_GRANTS_ENABLED", "1")
    db = tmp_path / "lex.db"
    conn = sqlite3.connect(str(db))
    conn.executescript("""
        CREATE TABLE lpms_firms (id INTEGER PRIMARY KEY, owner_user_id INTEGER);
        CREATE TABLE lpms_members (
            id INTEGER PRIMARY KEY, firm_id INTEGER, user_id INTEGER,
            role TEXT, active INTEGER DEFAULT 1, name TEXT
        );
        CREATE TABLE matters (id INTEGER PRIMARY KEY, owner_user_id INTEGER, team_id INTEGER);
        CREATE TABLE team_memberships (id INTEGER PRIMARY KEY, team_id INTEGER, user_id INTEGER, role TEXT);
        CREATE TABLE resource_grants (
            id INTEGER PRIMARY KEY, firm_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            resource_type TEXT NOT NULL, resource_id TEXT NOT NULL, level TEXT NOT NULL,
            granted_by INTEGER, created_at TEXT NOT NULL, revoked_at TEXT, revoked_by INTEGER
        );
        CREATE UNIQUE INDEX resource_grants_live
            ON resource_grants(firm_id, user_id, resource_type, resource_id) WHERE revoked_at IS NULL;
    """)
    # Firm 1 owned by user 100. Members: 100 (owner/senior) and 200 (junior).
    # Firm 2 owned by user 300; 300 is a member of firm 2 only.
    conn.executemany(
        "INSERT INTO lpms_firms (id, owner_user_id) VALUES (?, ?)", [(1, 100), (2, 300)],
    )
    conn.executemany(
        "INSERT INTO lpms_members (id, firm_id, user_id, role, active, name) VALUES (?,?,?,?,?,?)",
        [(1, 1, 100, 'senior', 1, 'Owner'),
         (2, 1, 200, 'junior', 1, 'Junior'),
         (3, 2, 300, 'senior', 1, 'OtherFirm')],
    )
    # Matter 5 belongs to user 100, no team. Junior 200 has NO role/ownership path to it.
    conn.execute("INSERT INTO matters (id, owner_user_id, team_id) VALUES (5, 100, NULL)")
    conn.commit()
    conn.close()

    app = Flask("test-resource-grants")
    app.extensions["lpms_db_path"] = str(db)
    return app


# ── 1. Additive: nothing changes without a grant ──────────────────────────────
def test_no_grant_member_still_denied(app_with_db):
    from utils.access import can_access, MATTER, VIEW, EDIT
    with app_with_db.app_context():
        assert can_access(200, MATTER, 5, VIEW) is False
        assert can_access(200, MATTER, 5, EDIT) is False


def test_owner_unaffected_by_grant_layer(app_with_db):
    from utils.access import can_access, MATTER, VIEW, EDIT, DELETE
    with app_with_db.app_context():
        assert can_access(100, MATTER, 5, VIEW) is True
        assert can_access(100, MATTER, 5, EDIT) is True
        assert can_access(100, MATTER, 5, DELETE) is True


# ── 2. A grant widens exactly the right actions ───────────────────────────────
def test_view_grant_confers_view_only(app_with_db):
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW, EDIT, DELETE, SHARE
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "view", granted_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is True
        assert can_access(200, MATTER, 5, EDIT) is False
        assert can_access(200, MATTER, 5, DELETE) is False
        assert can_access(200, MATTER, 5, SHARE) is False


def test_edit_grant_confers_view_and_edit_not_delete(app_with_db):
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW, EDIT, DELETE, SHARE
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "edit", granted_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is True
        assert can_access(200, MATTER, 5, EDIT) is True
        assert can_access(200, MATTER, 5, DELETE) is False
        assert can_access(200, MATTER, 5, SHARE) is False


def test_grant_upgrade_view_to_edit_is_idempotent(app_with_db):
    from utils import resource_grants
    from utils.access import can_access, MATTER, EDIT
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "view", granted_by=100) is True
        assert can_access(200, MATTER, 5, EDIT) is False
        assert resource_grants.grant(1, 200, MATTER, 5, "edit", granted_by=100) is True  # upgrade, no dup
        assert can_access(200, MATTER, 5, EDIT) is True
        # Only one live row exists (unique index would have rejected a dup insert).
        assert len(resource_grants.list_for_user(1, 200)) == 1


def test_bad_level_rejected(app_with_db):
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "admin", granted_by=100) is False
        assert can_access(200, MATTER, 5, VIEW) is False


# ── 3. Firm boundary + lifecycle: the cross-firm gate ─────────────────────────
def test_cross_firm_grant_is_inert(app_with_db):
    """A grant issued for firm 1 to user 300 — who is only a member of firm 2 —
    must NOT grant access: can_access re-checks live membership of the issuing firm."""
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW
    with app_with_db.app_context():
        assert resource_grants.grant(1, 300, MATTER, 5, "edit", granted_by=100) is True
        assert can_access(300, MATTER, 5, VIEW) is False


def test_deactivated_member_grant_is_inert(app_with_db):
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "view", granted_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is True
        # Deactivate the member → firm_member() returns None → grant inert.
        conn = sqlite3.connect(app_with_db.extensions["lpms_db_path"])
        conn.execute("UPDATE lpms_members SET active = 0 WHERE user_id = 200")
        conn.commit()
        conn.close()
        assert can_access(200, MATTER, 5, VIEW) is False


def test_revoke_makes_grant_inert_and_reissuable(app_with_db):
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "view", granted_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is True
        assert resource_grants.revoke(1, 200, MATTER, 5, revoked_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is False
        assert resource_grants.revoke(1, 200, MATTER, 5) is False  # nothing live left to revoke
        # Re-granting after revoke works (unique index only covers live rows).
        assert resource_grants.grant(1, 200, MATTER, 5, "view", granted_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is True


def test_kill_switch_disables_all_grants(app_with_db, monkeypatch):
    from utils import resource_grants
    from utils.access import can_access, MATTER, VIEW
    with app_with_db.app_context():
        assert resource_grants.grant(1, 200, MATTER, 5, "edit", granted_by=100) is True
        assert can_access(200, MATTER, 5, VIEW) is True
        monkeypatch.setenv("RESOURCE_GRANTS_ENABLED", "0")
        assert can_access(200, MATTER, 5, VIEW) is False  # switch off → override inert
        monkeypatch.setenv("RESOURCE_GRANTS_ENABLED", "1")
        assert can_access(200, MATTER, 5, VIEW) is True   # switch back on → live again


def test_list_for_resource(app_with_db):
    from utils import resource_grants
    from utils.access import MATTER
    with app_with_db.app_context():
        resource_grants.grant(1, 200, MATTER, 5, "view", granted_by=100)
        rows = resource_grants.list_for_resource(1, MATTER, 5)
        assert len(rows) == 1 and rows[0]["user_id"] == 200 and rows[0]["level"] == "view"
