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
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

from tests.test_vault_workspace import (  # noqa: E402
    Browser,
    real as _real_fixture,
    fresh_allowances as _fresh_allowances,
)

pytest_plugins = ("tests.test_vault_workspace",)
_ = (_real_fixture, _fresh_allowances)

ERASE = "/api/admin/erase-subject"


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
