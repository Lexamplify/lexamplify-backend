"""Tests for utils/rls.py — the Row-Level Security identity-GUC plumbing.

Two layers:
  1. GUC plumbing (always runs): the SET LOCAL is issued when RLS_ENABLED=1,
     skipped when off, skipped on a non-Postgres connection, and never raises.
     A real in-memory SQLite SQLAlchemy engine proves the install() hook is a
     no-op on SQLite (fail-open on non-Postgres).
  2. Policy enforcement (Postgres only, SKIPPED when unavailable): spins up a
     temp table + policy on a reachable Postgres test DB and proves the GUC
     actually restricts rows. Set TEST_DATABASE_URL (or a Postgres DATABASE_URL)
     to exercise it.
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils import rls


# ── a recording stand-in for a live connection ────────────────────────────────
class FakeConn:
    """Mimics the bits of a SQLAlchemy Connection utils/rls touches: a dialect
    name and exec_driver_sql(). Records every statement it is asked to run."""

    def __init__(self, dialect_name="postgresql"):
        self.dialect = type("D", (), {"name": dialect_name})()
        self.statements = []

    def exec_driver_sql(self, sql):
        self.statements.append(sql)


@pytest.fixture(autouse=True)
def _clean_rls_env(monkeypatch):
    """Each test controls the flag/GUC explicitly and starts from a clean
    install-registry so listener-dedup state never leaks between tests."""
    monkeypatch.delenv("RLS_ENABLED", raising=False)
    monkeypatch.delenv("RLS_GUC_NAME", raising=False)
    rls._installed_targets.clear()
    yield
    rls._installed_targets.clear()


# ── flag ───────────────────────────────────────────────────────────────────────
def test_disabled_by_default():
    assert rls.rls_enabled() is False


@pytest.mark.parametrize("val,expected", [
    ("1", True), ("true", True), ("on", True), ("YES", True), ("True", True),
    ("0", False), ("off", False), ("false", False), ("", False), ("nope", False),
])
def test_flag_parsing(monkeypatch, val, expected):
    monkeypatch.setenv("RLS_ENABLED", val)
    assert rls.rls_enabled() is expected


# ── GUC name ─────────────────────────────────────────────────────────────────
def test_guc_name_default():
    # Canonical GUC: the SAME one migrations/rls/ policies read and pg_compat sets.
    assert rls.guc_name() == "app.user_id"


def test_guc_name_override(monkeypatch):
    monkeypatch.setenv("RLS_GUC_NAME", "app.current_user_id")
    assert rls.guc_name() == "app.current_user_id"


def test_guc_name_rejects_injection(monkeypatch):
    # A name that isn't a safe namespace.identifier falls back to the default,
    # so nothing dangerous is ever interpolated into SET LOCAL.
    monkeypatch.setenv("RLS_GUC_NAME", "app.user_id; DROP TABLE users;--")
    assert rls.guc_name() == "app.user_id"


# ── build_set_local_sql (pure) ─────────────────────────────────────────────────
def test_build_sql_valid():
    assert rls.build_set_local_sql(42) == "SET LOCAL app.user_id = 42"


def test_build_sql_coerces_numeric_string():
    assert rls.build_set_local_sql("7") == "SET LOCAL app.user_id = 7"


@pytest.mark.parametrize("bad", [None, "", "abc", "1; DROP TABLE users", -1, "x"])
def test_build_sql_rejects_bad_uid(bad):
    assert rls.build_set_local_sql(bad) is None


def test_build_sql_honours_guc_override(monkeypatch):
    monkeypatch.setenv("RLS_GUC_NAME", "app.current_user_id")
    assert rls.build_set_local_sql(9) == "SET LOCAL app.current_user_id = 9"


# ── apply_identity: the SET LOCAL is issued iff enabled + Postgres ─────────────
def test_apply_identity_issues_set_local_when_enabled(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")
    conn = FakeConn("postgresql")
    issued = rls.apply_identity(conn, user_id=123)
    assert issued == "SET LOCAL app.user_id = 123"
    assert conn.statements == ["SET LOCAL app.user_id = 123"]


def test_apply_identity_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("RLS_ENABLED", raising=False)
    conn = FakeConn("postgresql")
    assert rls.apply_identity(conn, user_id=123) is None
    assert conn.statements == []


def test_apply_identity_skips_non_postgres(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")
    conn = FakeConn("sqlite")
    assert rls.apply_identity(conn, user_id=123) is None
    assert conn.statements == []


def test_apply_identity_skips_without_identity(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")
    conn = FakeConn("postgresql")
    # No user id passed and no request context -> nothing issued.
    assert rls.apply_identity(conn) is None
    assert conn.statements == []


def test_apply_identity_never_raises(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")

    class Boom:
        dialect = type("D", (), {"name": "postgresql"})()

        def exec_driver_sql(self, sql):
            raise RuntimeError("driver exploded")

    # Must swallow the driver error (fail-open) and report "not issued".
    assert rls.apply_identity(Boom(), user_id=1) is None


def test_apply_identity_reads_request_identity_contextvar(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")
    from utils import request_identity
    request_identity.set_identity(user_id=55, workspace_id=2, firm_id=None)
    try:
        conn = FakeConn("postgresql")
        issued = rls.apply_identity(conn)
        assert issued == "SET LOCAL app.user_id = 55"
    finally:
        request_identity.clear_identity()


# ── rls_session context manager ────────────────────────────────────────────────
def test_rls_session_sets_then_yields(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")
    conn = FakeConn("postgresql")
    with rls.rls_session(conn, user_id=8) as c:
        assert c is conn
    assert conn.statements == ["SET LOCAL app.user_id = 8"]


# ── install(): idempotent + fail-open no-op on SQLite ──────────────────────────
def test_install_noop_when_disabled():
    assert rls.install() is False


def test_install_registers_once_when_enabled(monkeypatch):
    monkeypatch.setenv("RLS_ENABLED", "1")
    from sqlalchemy import create_engine
    engine = create_engine("sqlite://")
    assert rls.install(engine) is True
    # Second call on the same engine must not stack a second listener.
    assert rls.install(engine) is True
    # Exactly one target recorded in the dedup registry.
    assert list(rls._installed_targets) == [id(engine)]
    engine.dispose()


def test_install_hook_is_harmless_on_sqlite(monkeypatch):
    """With RLS on, the begin-listener must NOT break a SQLite transaction (the
    dialect check skips it) — proving fail-open on a non-Postgres engine. This
    is the path the test-suite and local dev actually hit."""
    monkeypatch.setenv("RLS_ENABLED", "1")
    from sqlalchemy import create_engine, text
    engine = create_engine("sqlite://")
    assert rls.install(engine) is True
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY, owner INTEGER)")
        conn.exec_driver_sql("INSERT INTO t (owner) VALUES (1)")
        n = conn.execute(text("SELECT COUNT(*) FROM t")).scalar()
    assert n == 1
    engine.dispose()


# ── Postgres policy enforcement (SKIPPED unless a Postgres test DB is reachable)
def _pg_dsn():
    for var in ("TEST_DATABASE_URL", "RLS_TEST_DATABASE_URL", "DATABASE_URL"):
        raw = (os.getenv(var) or "").strip()
        if raw.startswith(("postgres://", "postgresql://")):
            import re
            return re.sub(r"^postgres(?:ql)?(\+\w+)?://", "postgresql://", raw, count=1)
    return None


@pytest.fixture
def pg_conn():
    dsn = _pg_dsn()
    if not dsn:
        pytest.skip("no Postgres test DB (set TEST_DATABASE_URL) — GUC plumbing covered above")
    psycopg2 = pytest.importorskip("psycopg2")
    try:
        conn = psycopg2.connect(dsn, connect_timeout=5)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Postgres test DB unreachable: {e}")
    conn.autocommit = True
    yield conn
    try:
        with conn.cursor() as c:
            c.execute("DROP TABLE IF EXISTS _rls_probe")
    finally:
        conn.close()


def test_policy_restricts_rows_to_guc(pg_conn):
    """End-to-end: a non-owner GUC sees zero rows; the owner GUC sees its row.
    Runs only when a Postgres test DB is reachable."""
    guc = rls.guc_name()
    with pg_conn.cursor() as c:
        c.execute("DROP TABLE IF EXISTS _rls_probe")
        c.execute("CREATE TABLE _rls_probe (id SERIAL PRIMARY KEY, owner_user_id INTEGER, note TEXT)")
        c.execute("INSERT INTO _rls_probe (owner_user_id, note) VALUES (1, 'a'), (2, 'b'), (1, 'c')")
        c.execute("ALTER TABLE _rls_probe ENABLE ROW LEVEL SECURITY")
        c.execute("ALTER TABLE _rls_probe FORCE ROW LEVEL SECURITY")
        c.execute(
            f"CREATE POLICY _rls_probe_sel ON _rls_probe FOR SELECT "
            f"USING (owner_user_id::text = NULLIF(current_setting('{guc}', true), ''))"
        )

        # As owner 1: sees exactly its 2 rows.
        c.execute("SELECT set_config(%s, %s, true)", (guc, "1"))
        c.execute("SELECT count(*) FROM _rls_probe")
        assert c.fetchone()[0] == 2

        # As owner 2: sees exactly its 1 row.
        c.execute("SELECT set_config(%s, %s, true)", (guc, "2"))
        c.execute("SELECT count(*) FROM _rls_probe")
        assert c.fetchone()[0] == 1

        # With no identity (GUC empty -> NULL predicate): fail closed, 0 rows.
        c.execute("SELECT set_config(%s, %s, true)", (guc, ""))
        c.execute("SELECT count(*) FROM _rls_probe")
        assert c.fetchone()[0] == 0
