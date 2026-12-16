"""
utils/vector_store.py
---------------------
A flag-gated RAG vector-store adapter.

Today the RAG store is a local SQLite table (`document_chunks`) with embeddings
kept as JSON text, and similarity is a brute-force cosine scan in Python over up
to 500 of the user's chunks per query (utils/rag_pipeline.search_chunks). That is
fine at small scale but it is O(n) per query, loads every row, and lives in an
on-box file separate from the RDS Postgres.

This adapter adds an OPTIONAL pgvector backend on the main Postgres (RDS): an
indexed ANN search done IN the database (`ORDER BY embedding <=> query`) so
retrieval scales and the vectors live with the rest of the data.

BACKEND SELECTION (RAG_VECTOR_BACKEND):
  "sqlite_json"  (DEFAULT) -> unchanged legacy path in rag_pipeline. This module
                 does nothing; behaviour is byte-identical to before.
  "pgvector"     -> use Postgres + pgvector. FAIL-SAFE: if psycopg2, a Postgres
                 DATABASE_URL, or the `vector` extension is unavailable, this
                 resolves back to "sqlite_json" so RAG never breaks.

DIMENSION: embeddings in this app are variable-width (nomic=768, openai
text-embedding-3-small=1536, local fallback=512). A single `vector(N)` column
can't hold mixed widths, so pgvector mode standardises on RAG_VECTOR_DIM
(default 1536). An operator enabling pgvector MUST configure the embedding model
to emit that width. A vector of any other length is SKIPPED (never written, never
truncated) and counted, with a one-line warning — so a dim misconfiguration is
loud and never corrupts the index.

Everything here is additive, reversible (flip the flag back), and off by default.
NOT deployed. psycopg2 is imported lazily and guarded so import never affects boot.
"""
from __future__ import annotations

import math
import os
import re
import time
import logging

_log = logging.getLogger(__name__)

_TABLE = "rag_chunks"
# {dsn: (ok, probed_at)} — don't re-probe every call. A True result is sticky
# (pgvector stays usable); a False result re-probes after _PROBE_FAIL_TTL so a
# transient outage at boot (DB briefly unreachable) doesn't disable pgvector for
# the whole process lifetime.
_availability_cache: dict = {}
_PROBE_FAIL_TTL = 60.0                 # seconds before a cached False is re-probed


def _flag() -> str:
    return (os.getenv("RAG_VECTOR_BACKEND", "sqlite_json") or "sqlite_json").strip().lower()


def vector_dim() -> int:
    try:
        return max(1, int(os.getenv("RAG_VECTOR_DIM", "1536")))
    except ValueError:
        return 1536


def _dsn() -> str | None:
    """A psycopg2-usable Postgres DSN from DATABASE_URL, or None if not Postgres."""
    raw = (os.getenv("DATABASE_URL", "") or "").strip()
    if not (raw.startswith("postgres://") or raw.startswith("postgresql://")):
        return None
    dsn = re.sub(r"^postgres(?:ql)?://", "postgresql://", raw, count=1)
    dsn = re.sub(r"[?&]channel_binding=[^&]+", "", dsn)   # psycopg2 can't parse Neon's channel_binding
    return dsn


def _connect():
    dsn = _dsn()
    if not dsn:
        return None
    import psycopg2          # guarded: only imported when a Postgres DSN exists
    return psycopg2.connect(dsn, connect_timeout=5)


def _pgvector_usable() -> bool:
    """True only if psycopg2 + a Postgres DSN + the `vector` extension are all
    present and the schema can be ensured. Cached per DSN (probe once)."""
    dsn = _dsn()
    if not dsn:
        return False
    cached = _availability_cache.get(dsn)
    if cached is not None:
        ok, probed_at = cached
        # True is sticky; a cached False expires so a transient boot-time outage
        # doesn't wedge pgvector off for the whole process.
        if ok or (time.monotonic() - probed_at) < _PROBE_FAIL_TTL:
            return ok
    ok = False
    try:
        import psycopg2  # noqa: F401
        ok = ensure_schema()
    except Exception as e:
        _log.warning("vector_store: pgvector unavailable (%s); using sqlite_json", e)
        ok = False
    _availability_cache[dsn] = (ok, time.monotonic())
    return ok


def active_backend() -> str:
    """Resolve the effective backend. 'pgvector' only when requested AND usable;
    otherwise 'sqlite_json'. Safe to call on every ingest/search."""
    if _flag() != "pgvector":
        return "sqlite_json"
    return "pgvector" if _pgvector_usable() else "sqlite_json"


def ensure_schema() -> bool:
    """Idempotently create the pgvector extension, table, and ANN index. Returns
    True on success, False (and logs) if anything is missing/not permitted — the
    caller then falls back to sqlite_json. Never raises."""
    conn = None
    try:
        conn = _connect()
        if conn is None:
            return False
        dim = vector_dim()
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {_TABLE} (
                    id           BIGSERIAL PRIMARY KEY,
                    user_id      INTEGER NOT NULL,
                    case_id      INTEGER,
                    document_id  INTEGER,
                    chunk_index  INTEGER,
                    chunk_text   TEXT,
                    embedding    vector({dim}),
                    created_at   TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            # Tenant-scoped lookups filter by user_id first, then ANN-rank.
            cur.execute(f"CREATE INDEX IF NOT EXISTS {_TABLE}_user_idx ON {_TABLE} (user_id)")
            cur.execute(f"CREATE INDEX IF NOT EXISTS {_TABLE}_doc_idx ON {_TABLE} (document_id)")
            # Cosine ANN index. ivfflat needs ANALYZE/rows to be effective but is
            # correct from empty; lists is a reasonable default for mid-size sets.
            cur.execute(
                f"CREATE INDEX IF NOT EXISTS {_TABLE}_embedding_idx "
                f"ON {_TABLE} USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)"
            )
        conn.commit()
        return True
    except Exception as e:
        _log.warning("vector_store: ensure_schema failed (%s)", e)
        try:
            if conn is not None:
                conn.rollback()
        except Exception:
            pass
        return False
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def to_vector_literal(embedding) -> str:
    """pgvector text literal: '[0.1,0.2,...]'. Pure + testable (no DB)."""
    return "[" + ",".join(repr(float(x)) for x in (embedding or [])) + "]"


def _scope_sql(user_id, case_id, document_id, scope):
    """Build the WHERE fragment + params mirroring search_chunks' scoping."""
    sql = " WHERE user_id = %s"
    params = [user_id]
    if scope == "current_case" and case_id is not None:
        sql += " AND case_id = %s"
        params.append(case_id)
    elif scope == "open_document":
        if document_id is not None:
            sql += " AND document_id = %s"
            params.append(document_id)
        if case_id is not None:
            sql += " AND case_id = %s"
            params.append(case_id)
    return sql, params


def upsert_chunks(user_id: int, case_id, document_id: int, items) -> dict:
    """Replace a document's chunks in the pgvector store.

    `items` is an iterable of (chunk_index, chunk_text, embedding). Returns
    {"written": n, "skipped": m} — a vector whose length != vector_dim() is
    SKIPPED (never truncated/padded) and counted. Never raises."""
    dim = vector_dim()
    written = skipped = 0
    conn = None
    try:
        conn = _connect()
        if conn is None:
            return {"written": 0, "skipped": 0, "error": "no_connection"}
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM {_TABLE} WHERE document_id = %s", (document_id,))
            for idx, text, emb in items:
                # Skip wrong-width vectors AND any with nan/inf — pgvector rejects
                # non-finite values ("NaN not allowed in vector"), which would abort
                # the whole transaction and lose every chunk for this document.
                if not emb or len(emb) != dim or not all(math.isfinite(x) for x in emb):
                    skipped += 1
                    continue
                cur.execute(
                    f"INSERT INTO {_TABLE} (user_id, case_id, document_id, chunk_index, chunk_text, embedding) "
                    f"VALUES (%s, %s, %s, %s, %s, %s::vector)",
                    (user_id, case_id, document_id, idx, text, to_vector_literal(emb)),
                )
                written += 1
        conn.commit()
        if skipped:
            _log.warning("vector_store: skipped %d chunk(s) with embedding dim != %d "
                         "(check the embedding model matches RAG_VECTOR_DIM)", skipped, dim)
        return {"written": written, "skipped": skipped}
    except Exception as e:
        _log.warning("vector_store: upsert failed (%s)", e)
        try:
            if conn is not None:
                conn.rollback()
        except Exception:
            pass
        return {"written": written, "skipped": skipped, "error": str(e)}
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def query(query_embedding, user_id: int, case_id=None, document_id=None,
          scope: str = "all_cases", top_k: int = 5) -> list[dict]:
    """Tenant-scoped cosine ANN search in Postgres. Returns the same row shape as
    rag_pipeline.search_chunks. On any error (or a mismatched query dim) returns
    [] so the caller can fall back. Never raises."""
    if not query_embedding or len(query_embedding) != vector_dim():
        _log.warning("vector_store: query embedding dim != %d; returning no matches", vector_dim())
        return []
    conn = None
    try:
        conn = _connect()
        if conn is None:
            return []
        where, params = _scope_sql(user_id, case_id, document_id, scope)
        qlit = to_vector_literal(query_embedding)
        sql = (
            f"SELECT id, document_id, case_id, chunk_index, chunk_text, "
            f"       1 - (embedding <=> %s::vector) AS similarity "
            f"FROM {_TABLE}{where} "
            f"ORDER BY embedding <=> %s::vector LIMIT %s"
        )
        args = [qlit] + params + [qlit, int(top_k)]
        with conn.cursor() as cur:
            cur.execute(sql, args)
            rows = cur.fetchall()
        out = []
        for r in rows:
            out.append({
                "chunk_id": r[0],
                "document_id": r[1],
                "case_id": r[2],
                "chunk_index": r[3],
                "text": r[4],
                "similarity": float(r[5]) if r[5] is not None else 0.0,
            })
        return out
    except Exception as e:
        _log.warning("vector_store: query failed (%s)", e)
        return []
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass
