"""
scripts/backfill_pgvector.py
----------------------------
One-off migration: copy existing RAG chunks from the legacy on-box SQLite store
(`instance/database.db` -> table `document_chunks`, embeddings as JSON) into the
pgvector store (`rag_chunks` on Postgres). Enabling RAG_VECTOR_BACKEND=pgvector
does NOT move old chunks; run this once to populate them.

SAFE BY DEFAULT:
  * --dry-run (default) reads + reports only; writes nothing.
  * Idempotent per document: upsert_chunks() deletes a document's rows before
    reinserting, so re-running never duplicates.
  * A chunk whose stored embedding length != RAG_VECTOR_DIM is SKIPPED and counted
    (never truncated) — a dim mismatch means the legacy embeddings were produced by
    a different model than pgvector is configured for; re-ingest those instead.

USAGE (on the box, after setting RAG_VECTOR_BACKEND=pgvector + RAG_VECTOR_DIM):
    python -m scripts.backfill_pgvector --dry-run          # inspect first
    python -m scripts.backfill_pgvector --execute          # actually write
    python -m scripts.backfill_pgvector --execute --sqlite instance/database.db

Requires a reachable Postgres (DATABASE_URL) with the `vector` extension; the
adapter's ensure_schema() creates the table/index on first use.
"""
from __future__ import annotations

import os
import sys
import json
import argparse
import sqlite3
from collections import defaultdict


def _load_sqlite_chunks(path: str):
    """Yield (user_id, case_id, document_id, chunk_index, text, embedding_list)."""
    if not os.path.exists(path):
        print(f"sqlite db not found: {path}", file=sys.stderr)
        return
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        try:
            rows = conn.execute(
                "SELECT user_id, case_id, document_id, chunk_index, chunk_text, embedding "
                "FROM document_chunks ORDER BY document_id, chunk_index"
            ).fetchall()
        except Exception as e:
            print(f"could not read document_chunks: {e}", file=sys.stderr)
            return
        for r in rows:
            try:
                emb = json.loads(r["embedding"])
            except Exception:
                emb = None
            yield (r["user_id"], r["case_id"], r["document_id"], r["chunk_index"],
                   r["chunk_text"], emb)
    finally:
        conn.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill legacy SQLite RAG chunks into pgvector")
    ap.add_argument("--sqlite", default=os.path.join("instance", "database.db"),
                    help="path to the legacy sqlite db (default instance/database.db)")
    ap.add_argument("--execute", action="store_true", help="actually write (default is a dry run)")
    ap.add_argument("--dry-run", action="store_true", help="report only (default)")
    args = ap.parse_args(argv)
    execute = args.execute and not args.dry_run

    from utils import vector_store
    dim = vector_store.vector_dim()

    # Group chunks per document so we upsert a whole document at once (matches the
    # ingest path's per-document replace semantics).
    by_doc = defaultdict(list)      # (user_id, case_id, document_id) -> [(idx, text, emb)]
    total = 0
    for user_id, case_id, document_id, idx, text, emb in _load_sqlite_chunks(args.sqlite):
        total += 1
        by_doc[(user_id, case_id, document_id)].append((idx, text, emb))

    print(f"source: {args.sqlite}")
    print(f"found {total} chunk(s) across {len(by_doc)} document(s); RAG_VECTOR_DIM={dim}")

    if execute:
        if vector_store.active_backend() != "pgvector":
            print("refusing --execute: pgvector backend is not active/usable "
                  "(set RAG_VECTOR_BACKEND=pgvector and ensure Postgres + the vector "
                  "extension are reachable)", file=sys.stderr)
            return 2

    docs = written = skipped = errors = 0
    for (user_id, case_id, document_id), items in by_doc.items():
        docs += 1
        local_skip = sum(1 for (_i, _t, e) in items if (not e or len(e) != dim))
        if not execute:
            skipped += local_skip
            written += len(items) - local_skip
            continue
        res = vector_store.upsert_chunks(user_id, case_id, document_id, items)
        written += res.get("written", 0)
        skipped += res.get("skipped", 0)
        if res.get("error"):
            errors += 1
            print(f"  doc {document_id}: ERROR {res['error']}", file=sys.stderr)

    mode = "EXECUTED" if execute else "DRY RUN"
    print(f"\n{mode}: documents={docs} would_write={written} skipped(dim_mismatch)={skipped} errors={errors}")
    if skipped:
        print("NOTE: skipped chunks have an embedding width != RAG_VECTOR_DIM — they were "
              "produced by a different embedding model. Re-ingest those documents instead.")
    if not execute:
        print("\n(dry run -- nothing written. re-run with --execute to apply.)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
