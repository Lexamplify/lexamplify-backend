"""
utils/rls.py
------------
Per-request identity GUC plumbing for PostgreSQL Row-Level Security (RLS).

RLS is a DEFENSE-IN-DEPTH backstop under the app-level tenant isolation in
`utils/access.py` (and the per-route owner/firm/workspace filters). Today a
forgotten `WHERE owner_user_id = ?` can leak another advocate's rows. With RLS
policies in force, the database itself refuses to return rows that don't match
the caller's identity — so a missed app-level check fails CLOSED at the DB.

For the database to know "who is asking" (the app connects through a pooled
role, so Postgres can't tell on its own), the caller's user id is pushed into a
session/transaction GUC that the policies read:

    SET LOCAL app.user_id = <uid>
    ...
    USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int)

This module issues that GUC. Everything here is:

  * FLAG-GATED by env RLS_ENABLED (default OFF). When off, every function is a
    complete no-op — nothing is issued, no listener is registered.
  * FAIL-OPEN, exactly like utils/vector_store.py: it NEVER raises. Not when
    disabled, not when the connection isn't PostgreSQL (e.g. the SQLite test
    DB), not when there is no request identity, not on any driver error. A
    failure to set the GUC must never break the query that follows.
  * ADDITIVE and REVERSIBLE: nothing changes behaviour until RLS_ENABLED=1 AND
    the SQL migration has been run AND policies have been enabled per table.
    Flip RLS_ENABLED back to off (and/or DISABLE the policies) to revert.

GUC NAME
  Default `app.user_id` — the SAME GUC the canonical RLS track in migrations/rls/
  uses, set by utils/pg_compat.py on every pooled-connection checkout. So this
  SET LOCAL path and the pg_compat checkout path drive ONE GUC and the ONE set of
  policies in migrations/rls/ works with either. (Override with RLS_GUC_NAME if you
  ever need a different name.) This module is the TRANSACTION-pooler-safe injector:
  SET LOCAL is transaction-scoped, so it is correct on Supabase's transaction
  pooler (:6543), whereas pg_compat's session GUC needs the session pooler. Pick
  ONE injector at cutover; both feed the same policies. See docs/RLS.md.

IDENTITY SOURCE
  The user id is taken from utils/request_identity.get_identity() (the same
  contextvar pg_compat reads), falling back to the Flask-JWT identity when a
  request context is active. In a background worker with no request context the
  identity is absent -> the GUC is set to nothing -> a NULL predicate hides
  every row (fail closed) once policies are enforced.

NOT WIRED / NOT DEPLOYED. To install the SQLAlchemy hook, add one line to
create_app() (see docs/RLS.md). This file only defines the machinery.
"""
from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager

_log = logging.getLogger(__name__)

# Default custom GUC. Postgres custom GUCs are `namespace.name`. This is the
# canonical GUC the migrations/rls/ policies read and pg_compat already sets, so
# this injector and that track agree out of the box.
_DEFAULT_GUC = "app.user_id"
# Only allow a safe `namespace.name` identifier (lowercase letters/digits/_),
# because the GUC name is interpolated into `SET LOCAL <name> = ...` (SET does
# not accept bind parameters for the setting name).
_GUC_RE = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")

# Guard against registering the SQLAlchemy listener more than once (create_app
# runs repeatedly under the test-suite). Keyed by id() of the listen target.
_installed_targets: set[int] = set()


# ── flag + config ────────────────────────────────────────────────────────────
def rls_enabled() -> bool:
    """True only when env RLS_ENABLED is an affirmative value. Default OFF."""
    return (os.getenv("RLS_ENABLED", "") or "").strip().lower() in (
        "1", "true", "on", "yes",
    )


def guc_name() -> str:
    """The identity GUC name. Env-overridable; falls back to the safe default if
    the override isn't a valid `namespace.name` identifier."""
    name = (os.getenv("RLS_GUC_NAME", _DEFAULT_GUC) or _DEFAULT_GUC).strip().lower()
    return name if _GUC_RE.match(name) else _DEFAULT_GUC


def _coerce_uid(user_id) -> int | None:
    """A non-negative int user id, or None. Never raises."""
    try:
        if user_id is None:
            return None
        uid = int(user_id)
        return uid if uid >= 0 else None
    except (TypeError, ValueError):
        return None


def build_set_local_sql(user_id) -> str | None:
    """The `SET LOCAL <guc> = <uid>` statement for this user id, or None when the
    id is missing/invalid. The uid is a validated Python int (safe to inline;
    SET LOCAL cannot take a bind parameter) and the GUC name is regex-validated.

    Pure/no side effects and NOT flag-gated, so tests can assert the exact SQL.
    """
    uid = _coerce_uid(user_id)
    if uid is None:
        return None
    return f"SET LOCAL {guc_name()} = {uid}"


# ── identity resolution ───────────────────────────────────────────────────────
def _identity_user_id() -> int | None:
    """The current caller's user id: the request-identity contextvar first (the
    same one pg_compat uses), then the Flask-JWT identity. None if neither."""
    try:
        from utils.request_identity import get_identity
        uid = get_identity()[0]
        if uid is not None:
            return _coerce_uid(uid)
    except Exception:
        pass
    try:
        from flask_jwt_extended import get_jwt_identity
        return _coerce_uid(get_jwt_identity())
    except Exception:
        return None


# ── connection helpers ─────────────────────────────────────────────────────────
def _connection_is_postgres(conn) -> bool:
    """Best-effort: is this a PostgreSQL connection? Handles SQLAlchemy
    Connection/Engine (``.dialect.name``) and a raw psycopg2 connection."""
    dialect = getattr(conn, "dialect", None)
    name = getattr(dialect, "name", None)
    if name:
        return name == "postgresql"
    module = (type(conn).__module__ or "").lower()
    return "psycopg" in module


def _exec(conn, sql: str) -> None:
    """Execute a bare SQL string on a SQLAlchemy Connection or a raw DBAPI conn."""
    if hasattr(conn, "exec_driver_sql"):          # SQLAlchemy Connection
        conn.exec_driver_sql(sql)
    elif hasattr(conn, "cursor"):                 # raw DBAPI connection
        cur = conn.cursor()
        try:
            cur.execute(sql)
        finally:
            try:
                cur.close()
            except Exception:
                pass
    elif hasattr(conn, "execute"):                # last resort
        conn.execute(sql)
    else:
        raise TypeError("unsupported connection object for RLS GUC")


def apply_identity(connection, user_id=None) -> str | None:
    """Issue `SET LOCAL <guc> = <uid>` on a live connection for the current
    (or given) user. Returns the SQL that was issued, or None if it was skipped
    (flag off, non-Postgres connection, no identity, or any error). NEVER raises.
    """
    try:
        if not rls_enabled():
            return None
        uid = user_id if user_id is not None else _identity_user_id()
        sql = build_set_local_sql(uid)
        if not sql:
            return None
        if not _connection_is_postgres(connection):
            return None
        _exec(connection, sql)
        return sql
    except Exception:
        # Fail-open: a GUC failure must never break the caller's query.
        _log.debug("RLS apply_identity skipped (fail-open)", exc_info=True)
        return None


@contextmanager
def rls_session(connection, user_id=None):
    """Context manager that sets the identity GUC for the enclosed block. Because
    `SET LOCAL` is transaction-scoped, it clears automatically at COMMIT/ROLLBACK
    — no teardown needed. Fail-open: yields the connection regardless."""
    apply_identity(connection, user_id)
    try:
        yield connection
    finally:
        pass


# ── SQLAlchemy install hook ─────────────────────────────────────────────────────
def _resolve_engine(target):
    """Resolve `target` (a Flask-SQLAlchemy ``db``, an Engine, or None) to an
    object we can attach a listener to. None -> the base Engine class (listens
    for every engine; the per-event dialect check keeps it PG-only)."""
    if target is None:
        from sqlalchemy.engine import Engine
        return Engine
    if hasattr(target, "dialect") or hasattr(target, "connect"):
        return target                       # already an Engine (or Engine class)
    engine = getattr(target, "engine", None)  # Flask-SQLAlchemy db.engine
    if engine is not None:
        return engine
    return None


def install(target=None) -> bool:
    """Register a SQLAlchemy ``begin`` listener that sets the identity GUC at the
    start of every transaction, so RLS policies see the caller. Safe to call
    unconditionally from create_app():

      * No-op (returns False) when RLS_ENABLED is off.
      * Skips any non-PostgreSQL transaction at event time (SQLite dev/test).
      * Idempotent — a repeated call on the same target does not stack listeners.
      * NEVER raises.

    With no `target`, listens on the base Engine class (covers every engine,
    PG-only via the dialect check) — so the create_app wiring needs no app
    context. Pass the Flask-SQLAlchemy ``db`` or a specific Engine to scope it.
    """
    try:
        if not rls_enabled():
            return False
        from sqlalchemy import event
        listen_target = _resolve_engine(target)
        if listen_target is None:
            return False
        key = id(listen_target)
        if key in _installed_targets:
            return True

        @event.listens_for(listen_target, "begin")
        def _lx_rls_on_begin(conn):          # conn: SQLAlchemy Connection
            try:
                if getattr(conn.dialect, "name", None) != "postgresql":
                    return
                sql = build_set_local_sql(_identity_user_id())
                if sql:
                    conn.exec_driver_sql(sql)
            except Exception:
                # Fail-open inside the hot path.
                pass

        _installed_targets.add(key)
        return True
    except Exception:
        _log.debug("RLS install skipped (fail-open)", exc_info=True)
        return False


__all__ = [
    "rls_enabled",
    "guc_name",
    "build_set_local_sql",
    "apply_identity",
    "rls_session",
    "install",
]
