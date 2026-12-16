"""
utils/doc_purge.py — DPDP (Digital Personal Data Protection Act, 2023) erasure helper.

When a user deletes a document from the Case Vault, deleting the ``case_vault``
row alone leaves the document's DERIVED data orphaned:

  * RAG text chunks + their embeddings — ``document_chunks`` (local SQLite,
    ``instance/database.db``; the embedding is a JSON column in that same
    table, so there is no separate "embeddings" table to clean).
  * Document Hub extracted text (per-page OCR) — ``dms_pages`` (+ the
    ``dms_docs`` metadata row), when the doc went through the hub.
  * On-disk blob — when ``DOC_STORAGE=disk`` the ``case_vault.file_blob``
    value is a ``@lexblob:v1:`` reference to a file under ``DOC_STORAGE_DIR``;
    deleting the row orphans that file.
  * Local firm-library vector — ChromaDB ``firm_library`` collection, keyed by
    ``str(doc_id)`` (only populated when a doc was saved to the Firm Library AND
    ``LOCAL_VECTOR_SEARCH=1``; off by default).

NOT touched, by design:
  * Pinecone (``legal-cases`` namespace) is the firm-wide PUBLIC case-law corpus.
    User-uploaded documents are never upserted there (ingestion is only via
    ``worker.py`` / ``mass_ingestion.py`` / ``ingest.py`` for public judgments),
    so there is nothing per-user to erase from Pinecone.

``purge_document_derived_data`` is reusable and idempotent: deleting an
already-deleted document, or one that never had chunks/vectors/blob, is a
no-op and never raises. Every store is wrapped in its own try/except so one
store's failure can never abort the others or the request that called it — the
primary ``case_vault`` row delete has already been committed by the caller.
"""
import logging
import os
import sqlite3

_log = logging.getLogger(__name__)

# Matches the path every other raw-SQLite caller in this codebase uses
# (routes/document_routes.py DB_PATH, utils/rag_pipeline.py). The pg_compat
# shim redirects this to the configured Postgres DB on prod deploys.
_DEFAULT_DB_PATH = os.path.join("instance", "database.db")


def purge_document_derived_data(user_id, doc_id, *, blob_ref=None, db_path=None, log=None):
    """Best-effort, fault-tolerant removal of every piece of data DERIVED from a
    Case Vault document, for DPDP erasure. Call AFTER the primary ``case_vault``
    row delete has succeeded.

    Args:
        user_id:   owner of the document (kept for signature/contract clarity and
                   future per-user scoping; chunk/vector/blob removal is keyed by
                   the globally-unique ``doc_id``).
        doc_id:    the ``case_vault.id`` whose derived data must be erased.
        blob_ref:  the row's ``case_vault.file_blob`` value, captured by the
                   caller BEFORE it deleted the row. Needed to remove an on-disk
                   blob (``DOC_STORAGE=disk``); harmless/no-op for in-row blobs or
                   when None.
        db_path:   override the SQLite path (defaults to instance/database.db).
        log:       optional callable(str) for diagnostics; defaults to module logger.

    Returns a dict summarising what was removed — never raises.
    """
    warn = log or _log.warning
    path = db_path or _DEFAULT_DB_PATH
    summary = {
        "document_chunks_deleted": 0,
        "dms_pages_deleted": 0,
        "dms_docs_deleted": 0,
        "chroma_deleted": False,
        "blob_file_deleted": False,
    }

    # Use a dedicated short-lived connection, fully isolated from the caller's
    # request transaction: a failure here must never roll back (or be rolled
    # back by) the already-committed row delete.
    conn = None
    try:
        conn = sqlite3.connect(path, timeout=30)
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
        except Exception:
            pass

        # 1. RAG chunks + embeddings (embedding is a column of this table).
        try:
            cur = conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (doc_id,))
            conn.commit()
            summary["document_chunks_deleted"] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        except Exception as exc:  # noqa: BLE001 - one store failing must not stop the rest
            warn(f"[doc_purge] document_chunks delete failed for doc {doc_id}: {exc}")

        # 2. Document Hub extracted text (per-page OCR) + metadata row. Lives in
        #    the same SQLite DB locally and on Postgres-main deploys; on deploys
        #    that keep a SEPARATE instance/dms_hub.db SQLite, these tables simply
        #    don't exist on this connection and the "no such table" error is
        #    swallowed (see module docstring / follow-up note in the report).
        try:
            cur = conn.execute("DELETE FROM dms_pages WHERE doc_id = ?", (doc_id,))
            conn.commit()
            summary["dms_pages_deleted"] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        except Exception as exc:  # noqa: BLE001
            warn(f"[doc_purge] dms_pages delete skipped for doc {doc_id}: {exc}")
        try:
            cur = conn.execute("DELETE FROM dms_docs WHERE doc_id = ?", (doc_id,))
            conn.commit()
            summary["dms_docs_deleted"] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        except Exception as exc:  # noqa: BLE001
            warn(f"[doc_purge] dms_docs delete skipped for doc {doc_id}: {exc}")
    except Exception as exc:  # noqa: BLE001 - could not even open the DB; the other stores below still run
        warn(f"[doc_purge] could not open DB {path} for doc {doc_id}: {exc}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    # 3. Local firm-library vector (ChromaDB). Keyed by str(doc_id). Already
    #    internally guarded (and a no-op when LOCAL_VECTOR_SEARCH is off);
    #    double-isolated here so an import/model hiccup can't propagate.
    try:
        from utils import local_search
        local_search.delete_document(doc_id)
        summary["chroma_deleted"] = True
    except Exception as exc:  # noqa: BLE001
        warn(f"[doc_purge] chroma delete skipped for doc {doc_id}: {exc}")

    # 4. On-disk blob file (DOC_STORAGE=disk). discard() is a no-op for a plain
    #    in-row blob or a None value, so this is safe regardless of backend.
    try:
        if blob_ref is not None:
            from utils import doc_storage
            summary["blob_file_deleted"] = bool(doc_storage.discard(blob_ref, log=warn))
    except Exception as exc:  # noqa: BLE001
        warn(f"[doc_purge] on-disk blob discard skipped for doc {doc_id}: {exc}")

    return summary
