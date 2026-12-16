# RAG vector store — optional pgvector backend

The RAG store has two backends, selected by `RAG_VECTOR_BACKEND`:

| value | what it does | default |
|---|---|---|
| `sqlite_json` | Legacy path: embeddings as JSON in the on-box SQLite `document_chunks` table; brute-force cosine in Python over ≤500 of the user's chunks per query. | **yes** |
| `pgvector` | Indexed cosine ANN search in Postgres (RDS) via the `vector` extension; vectors live with the rest of the data and scale past the brute-force scan. | — |

`pgvector` is **fail-safe**: if psycopg2, a Postgres `DATABASE_URL`, or the `vector`
extension is unavailable, the adapter silently resolves back to `sqlite_json`, so
RAG never breaks. It is **off by default and not deployed**.

## Enabling pgvector (operator)

1. Ensure the `vector` extension is available on RDS (`CREATE EXTENSION vector`
   needs `rds_superuser`; the app runs `CREATE EXTENSION IF NOT EXISTS` on first
   use and falls back cleanly if it can't).
2. **Standardise the embedding dimension.** Embeddings here are variable-width
   (nomic = 768, OpenAI `text-embedding-3-small` = 1536, local fallback = 512). A
   `vector(N)` column holds one width, so set the embedding model and
   `RAG_VECTOR_DIM` to match. A chunk whose embedding length ≠ `RAG_VECTOR_DIM` is
   **skipped** (never truncated) and logged — a dim mismatch is loud, not silent
   corruption.
3. Set on the box (`/etc/lexamplify/backend.env`) and restart:
   ```
   RAG_VECTOR_BACKEND=pgvector
   RAG_VECTOR_DIM=1536            # must equal the embedding model's width
   ```

The adapter creates `rag_chunks` (+ `user_id`, `document_id` btree indexes and an
`ivfflat` cosine index) idempotently on first use.

## Migrating existing chunks

Enabling pgvector does **not** copy existing SQLite chunks. Re-ingest documents
(the ingest path writes to whichever backend is active) to populate `rag_chunks`.
A one-off backfill script can be added later if needed.

## Rollback

Set `RAG_VECTOR_BACKEND=sqlite_json` (or unset it) and restart. The SQLite store is
untouched by pgvector mode, so rollback is immediate and lossless.

## Scope / tenant isolation

`query()` filters by `user_id` first, then ANN-ranks — same scoping as
`search_chunks` (`current_case` / `open_document` / `all_cases`). The vectors are
tenant-scoped exactly as the legacy path is.
