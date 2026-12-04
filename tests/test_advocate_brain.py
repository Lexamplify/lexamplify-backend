"""Advocate brain — per-advocate retrieval substrate (flag-gated, default off).

Offline and deterministic: no Postgres, no network, no API credit. The RAG
embedding call is monkeypatched to a deterministic local vector, and the
pgvector store is replaced with an in-memory fake that enforces the SAME
`user_id` tenant filter the real adapter does. The legacy SQLite chunk store
runs for real against a throw-away instance/database.db.

Proves:
  (a) with RAG_INGEST_ENABLED on, a document ingest populates the owner's own
      vector store — and ONLY the owner's;
  (b) with RAG_RETRIEVE_ENABLED on, retrieval returns strictly the asking
      advocate's own chunks (no cross-tenant leakage — the critical assertion);
  (c) with both flags off, behaviour is byte-identical to today (the vector
      store is never touched on ingest, and retrieval is a complete no-op).
"""
import os
import sqlite3

import pytest

from utils import rag_pipeline as rp
from utils import vector_store as vs


DOC_A = ("The arbitration seat shall be Mumbai and the governing law is the "
         "Arbitration and Conciliation Act 1996. Notice period is 30 days.")
DOC_B = ("Reliance confidential merger: consideration of five hundred crore "
         "rupees payable on completion, subject to CCI approval.")


class _FakeStore:
    """In-memory stand-in for utils.vector_store, tenant-aware exactly like the
    real pgvector adapter (filter by user_id first)."""

    def __init__(self):
        self.rows = []  # each: dict(user_id, case_id, document_id, chunk_index, text, embedding)

    def upsert_chunks(self, user_id, case_id, document_id, items):
        # Mirror the real adapter: replace this document's chunks, then insert.
        self.rows = [r for r in self.rows if r["document_id"] != document_id]
        written = 0
        for idx, text, emb in items:
            self.rows.append({
                "user_id": user_id, "case_id": case_id, "document_id": document_id,
                "chunk_index": idx, "text": text, "embedding": emb,
            })
            written += 1
        return {"written": written, "skipped": 0}

    def query(self, query_embedding, user_id, case_id=None, document_id=None,
              scope="all_cases", top_k=5):
        # STRICT tenant filter — the real WHERE user_id = %s.
        mine = [r for r in self.rows if r["user_id"] == user_id]
        return [{
            "chunk_id": i, "document_id": r["document_id"], "case_id": r["case_id"],
            "chunk_index": r["chunk_index"], "text": r["text"], "similarity": 1.0,
        } for i, r in enumerate(mine[:top_k])]


@pytest.fixture
def brain(tmp_path, monkeypatch):
    """Isolated env: deterministic embeddings, real throw-away SQLite chunk
    store, sqlite_json backend (no Postgres), both flags cleared."""
    monkeypatch.chdir(tmp_path)
    os.makedirs("instance", exist_ok=True)
    conn = sqlite3.connect(os.path.join("instance", "database.db"))
    conn.execute(
        "CREATE TABLE document_chunks ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, case_id TEXT,"
        " document_id INTEGER, chunk_index INTEGER, chunk_text TEXT, embedding TEXT,"
        " created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.commit()
    conn.close()

    # Deterministic, offline embedding shared by ingest AND search.
    monkeypatch.setattr(rp, "get_embedding",
                        lambda text: rp._generate_local_fallback_embedding(text))

    # Force the legacy sqlite_json backend so active_backend() never probes a DB.
    monkeypatch.delenv("RAG_VECTOR_BACKEND", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    vs._availability_cache.clear()
    monkeypatch.delenv("RAG_INGEST_ENABLED", raising=False)
    monkeypatch.delenv("RAG_RETRIEVE_ENABLED", raising=False)
    return tmp_path


def _sqlite_chunk_count(document_id):
    conn = sqlite3.connect(os.path.join("instance", "database.db"))
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE document_id = ?", (document_id,)
        ).fetchone()[0]
    finally:
        conn.close()


# ── flag plumbing ──────────────────────────────────────────────────────────

def test_flags_default_off(brain):
    assert rp.advocate_brain_ingest_enabled() is False
    assert rp.advocate_brain_retrieve_enabled() is False


def test_flags_read_truthy_values(brain, monkeypatch):
    monkeypatch.setenv("RAG_INGEST_ENABLED", "true")
    monkeypatch.setenv("RAG_RETRIEVE_ENABLED", "1")
    assert rp.advocate_brain_ingest_enabled() is True
    assert rp.advocate_brain_retrieve_enabled() is True
    monkeypatch.setenv("RAG_INGEST_ENABLED", "off")
    assert rp.advocate_brain_ingest_enabled() is False


# ── (a) ingest populates the owner's store, owner-only ───────────────────────

def test_ingest_populates_advocate_brain_for_owner_only(brain, monkeypatch):
    store = _FakeStore()
    monkeypatch.setattr(vs, "upsert_chunks", store.upsert_chunks)
    monkeypatch.setenv("RAG_INGEST_ENABLED", "true")

    n_a = rp.ingest_document(document_id=101, case_id="caseA", user_id=1, text=DOC_A)
    n_b = rp.ingest_document(document_id=202, case_id="caseB", user_id=2, text=DOC_B)

    assert n_a > 0 and n_b > 0
    # SQLite (legacy) store got both documents too — ingest is additive.
    assert _sqlite_chunk_count(101) == n_a
    assert _sqlite_chunk_count(202) == n_b

    # Every advocate-brain row is tagged with its owning advocate's user_id.
    assert store.rows, "advocate brain should be populated when RAG_INGEST_ENABLED=on"
    assert {r["user_id"] for r in store.rows if r["document_id"] == 101} == {1}
    assert {r["user_id"] for r in store.rows if r["document_id"] == 202} == {2}

    # A tenant-scoped query returns ONLY the owner's chunks.
    owner1 = store.query(rp.get_embedding("arbitration"), user_id=1)
    owner2 = store.query(rp.get_embedding("merger"), user_id=2)
    assert owner1 and all("Mumbai" in h["text"] or "arbitration" in h["text"].lower() for h in owner1)
    assert all(h["document_id"] == 101 for h in owner1)
    assert all(h["document_id"] == 202 for h in owner2)


# ── (b) retrieval is strictly tenant-scoped — THE CRITICAL ASSERTION ─────────

def test_retrieval_returns_only_that_advocates_chunks(brain, monkeypatch):
    # Populate the REAL SQLite chunk store for two advocates via the legacy
    # path (ingest flag off), then retrieve through the real search_chunks.
    rp.ingest_document(document_id=101, case_id="caseA", user_id=1, text=DOC_A)
    rp.ingest_document(document_id=202, case_id="caseB", user_id=2, text=DOC_B)

    monkeypatch.setenv("RAG_RETRIEVE_ENABLED", "true")

    grounding_1 = rp.retrieve_advocate_grounding("arbitration seat", user_id=1)
    grounding_2 = rp.retrieve_advocate_grounding("merger consideration", user_id=2)

    assert grounding_1, "advocate 1 should get their own grounding"
    assert grounding_2, "advocate 2 should get their own grounding"

    # Advocate 1 sees ONLY their own document — never advocate 2's confidential text.
    assert "Mumbai" in grounding_1
    assert "Reliance" not in grounding_1
    assert "merger" not in grounding_1.lower()

    # ...and symmetrically for advocate 2.
    assert "Reliance" in grounding_2
    assert "Mumbai" not in grounding_2

    # An advocate with no documents of their own gets nothing (no leakage).
    assert rp.retrieve_advocate_grounding("arbitration seat", user_id=999) == ""


# ── (c) both flags off = no behaviour change ─────────────────────────────────

def test_both_flags_off_ingest_never_touches_vector_store(brain, monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("vector_store.upsert_chunks must NOT be called with the flag off")

    monkeypatch.setattr(vs, "upsert_chunks", _boom)
    # Flags unset (default off) via the fixture.

    n = rp.ingest_document(document_id=303, case_id="caseC", user_id=3, text=DOC_A)

    assert n > 0
    assert _sqlite_chunk_count(303) == n   # legacy SQLite path unchanged


def test_both_flags_off_retrieve_is_a_complete_noop(brain, monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("search_chunks must NOT be called with the flag off")

    monkeypatch.setattr(rp, "search_chunks", _boom)
    # Flag unset (default off) via the fixture.

    assert rp.retrieve_advocate_grounding("anything at all", user_id=1) == ""
