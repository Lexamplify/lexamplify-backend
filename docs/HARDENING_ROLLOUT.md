# Platform hardening — production rollout plan

Plan only. Nothing here has been deployed. Written 2026-12-04 for the merged
`feat/platform-code-half` stack (PR #15, flag-off). Deploy on the founder's go,
one piece at a time, each with its own verify + rollback.

Prod reality this plan is written against (verify before acting):
- Live app: https://app.lexamplify.com on the SHARED Sociovia EC2
  (`ubuntu@13.204.142.68`), gunicorn `127.0.0.1:8200` behind Caddy, code in
  `/opt/lexamplify`, env in `/etc/lexamplify/backend.env` (600 root:root).
- Prod DB is **Supabase Postgres via the transaction pooler `:6543`** (NOT RDS —
  the `PGVECTOR_BACKEND.md` text says RDS and is stale on that point; Supabase
  supports pgvector natively, so the mechanism still applies).
- Deploy path is **CI on push to `release/founder-testing`**
  (`.github/workflows/deploy-ec2.yml`: git reset --hard + pip + restart + ping).
  CI does not touch `backend.env`, so env changes made on the box persist across
  deploys.
- Founder is live-testing; treat any blip as user-visible. Box disk was ~92%.

---

## Stage 0 — Prerequisites (gate everything below)

These are not optional; each piece below assumes they hold.

1. **Get the code onto the deploy line.** The merged work lives on
   `feat/platform-code-half`, which is ~379 ahead / ~466 behind
   `release/founder-testing`. PR #15 merged into a *synthetic* base, so the
   deploy line does **not** contain it yet. The clean way to land it without
   dragging 466 commits of divergence is a fresh branch off the deploy tip with
   just the hardening commits cherry-picked:
   ```
   git fetch origin
   git checkout -b chore/hardening-rollout origin/release/founder-testing
   git cherry-pick <p0-hardening commits>..<platform-code-half commits>
   # resolve any conflicts, run the suite, open a PR INTO release/founder-testing
   ```
   This is its own task (the "get it onto a deploy line" option). Until it is
   done, nothing below can be enabled in prod. Everything else in this plan is
   the *post-landing* enable sequence.

2. **Confirm Redis.** The circuit breaker, dead-letter store, durable Celery
   worker, and the operator DLQ endpoint all need `REDIS_URL` set and Redis
   reachable. `backend.env.example` ships it commented out, so confirm the live
   box actually has `REDIS_URL=redis://...@127.0.0.1:6379/0` (auth included) and
   that `redis-cli -u "$REDIS_URL" ping` returns PONG. If Redis is not present,
   the Celery and reliability pieces are no-ops / fall back — do not enable them
   until Redis is confirmed.

3. **Pin the embedding width (only matters for pgvector).** The embedding chain
   is `groq/nomic-embed-text-v1.5` (768) → `openai/text-embedding-3-small`
   (1536) → local fallback (512). Prod is OpenAI-only (GROQ key removed), so it
   currently emits **1536-dim** vectors — an *accidental* match to the
   `RAG_VECTOR_DIM=1536` default. Before enabling pgvector, make it deterministic
   by pinning `EMBEDDING_MODEL=openai/text-embedding-3-small` on the box.
   Otherwise a future GROQ key silently reverts embeddings to 768 and every chunk
   gets skipped by the dim guard.

4. **Disk headroom.** Box was ~92% full. No piece here is large, but confirm
   `df -h` has room before a deploy that reinstalls deps.

---

## Rollout order (safest first)

Each step is independently reversible. Do them one at a time, verify, then move
on. Stop at any point — the pieces do not depend on each other.

| # | Piece | Flag / action | Risk | Reversible |
|---|---|---|---|---|
| A | Code-only fixes (IDOR gates, operator endpoints, search_chunks fallback) | none — live on deploy | low | redeploy prior code |
| B | Dead-letter store | `AI_DLQ_ENABLED` (default on) | very low | set to 0 |
| C | Durable Celery worker | systemd unit | low | disable unit |
| D | Circuit breaker | `AI_CIRCUIT_BREAKER_ENABLED=1` | low | set to 0 |
| E | OpenTelemetry | `AI_OTEL_ENABLED=1` + endpoint | low | set to 0 |
| F | pgvector RAG backend | `RAG_VECTOR_BACKEND=pgvector` + backfill | medium | set to sqlite_json |

The eval harness (`evals/`) is CLI-only with no runtime wiring — it has nothing
to enable in prod; run it in CI or by hand (`python -m evals.run_evals`).

---

### A. Code-only fixes — ACTIVE ON DEPLOY, no flag

The moment the branch deploys, these are live with no toggle:
- Job-id IDOR gates (contract stream/status, library headnote stream) —
  fail-closed. A client that relied on reading a job id it never owned would now
  get 404; that is the intended fix, but confirm the real UI always dispatches
  then streams its *own* id (it does — ownership is recorded on dispatch).
- `generate_headnote` now returns 503 (not a job_id) if the ownership write
  fails — louder failure, no silent dead job.
- `search_chunks` falls back to the SQLite scan when pgvector returns empty.
  While pgvector is off (default) this path is never taken.
- Operator endpoints `GET /api/admin/platform/{health,dlq,circuit}` —
  admin-gated, read-only, no secrets returned.

**Verify after deploy:** app boots (`/api/ping` → `{db:true,ok:true}`); an admin
hits `/api/admin/platform/health` and gets the flag/redis/celery snapshot; a
normal headnote + contract flow still works end to end for the owner.

**Rollback:** redeploy the previous commit. No data migration to undo.

---

### B. Dead-letter store (`AI_DLQ_ENABLED`, default on)

Records failed Celery task metadata (no args/contract text) to Redis so the
`/api/admin/platform/dlq` endpoint can show recent failures. Default-on, so it
activates with the deploy; it is metadata-only and best-effort (never breaks a
task). Needs Redis (Stage 0.2).

**Verify:** force or wait for a task failure; it appears in `/dlq`.
**Rollback:** `AI_DLQ_ENABLED=0` in `backend.env` + restart.

---

### C. Durable Celery worker (systemd unit)

Makes contract/headnote jobs survive a web restart. Until the worker runs, the
app keeps using its safe in-process fallback — so this is zero-risk to the web
app itself. Needs Redis.

```
sudo cp /opt/lexamplify/deploy/aws/lexamplify-celery.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lexamplify-celery
systemctl status lexamplify-celery        # active (running)
journalctl -u lexamplify-celery -f        # watch it pick up jobs
```
No new env — the worker reuses `REDIS_URL`.

**Verify:** start a contract analysis; confirm it routes to Celery (not the
thread fallback). Start one, then `sudo systemctl restart lexamplify-celery` —
it should resume, not fail with "server restarted".
**Rollback:** `sudo systemctl disable --now lexamplify-celery`; the app reverts
to the in-process fallback automatically.

**Shared-box note:** this adds a long-running process to the shared Sociovia EC2.
Confirm it does not contend with the ~19 Sociovia containers for memory; the unit
is single-worker, prefetch 1, so footprint is small, but watch `free -m` after
enabling.

---

### D. Circuit breaker (`AI_CIRCUIT_BREAKER_ENABLED=1`)

Opens per-provider after repeated AI-egress failures so a dead/hard-rate-limited
provider fails fast instead of being hammered. No-op when the flag is off. Needs
Redis for cross-process breaker state. The review fix (commit `5edbe2e1`) ensures
an open breaker fails fast without retry-sleep.

```
AI_CIRCUIT_BREAKER_ENABLED=1     # in backend.env, then restart backend
```
**Verify:** `/api/admin/platform/circuit` shows provider state; under a forced
provider outage the breaker opens and requests fail fast.
**Rollback:** set to 0 + restart. State in Redis is harmless when the flag is off.

---

### E. OpenTelemetry (`AI_OTEL_ENABLED=1` + `OTEL_EXPORTER_OTLP_ENDPOINT`)

One metadata-only span per `completion()` (feature, model, provider, token
counts, outcome — no prompt/response text). Fail-open: a tracer fault never
breaks the call. The OTLP exporter needs an endpoint to ship to (the box has
otel api+sdk; instrumentation packages are optional).

```
AI_OTEL_ENABLED=1
OTEL_EXPORTER_OTLP_ENDPOINT=<collector endpoint>   # e.g. the Grafana/OTLP sink
```
**Verify:** `/api/admin/platform/health` shows `otel:true`; spans arrive at the
collector after a few AI calls.
**Rollback:** set `AI_OTEL_ENABLED=0` + restart.

---

### F. pgvector RAG backend (`RAG_VECTOR_BACKEND=pgvector`)

Moves RAG similarity search into Postgres (indexed ANN) instead of the on-box
SQLite brute-force scan. Fail-safe: if psycopg2 / a Postgres DSN / the `vector`
extension is unavailable it silently resolves back to `sqlite_json`. Highest-risk
piece here because it changes the retrieval path and needs a backfill.

Pre-flight (in addition to Stage 0.3 embedding pin):
- Confirm the Supabase role can `CREATE EXTENSION IF NOT EXISTS vector` (the
  adapter runs it on first use and falls back cleanly if denied). On Supabase,
  `vector` is usually enabled from the dashboard Extensions page.
- Confirm `DATABASE_URL` the app uses is a Postgres DSN the adapter can parse
  (it strips Neon `channel_binding`; the Supabase pooler DSN parses fine).

Enable:
```
RAG_VECTOR_BACKEND=pgvector
RAG_VECTOR_DIM=1536                 # must equal the embedding width (Stage 0.3)
# EMBEDDING_MODEL=openai/text-embedding-3-small   # pinned in Stage 0.3
# then restart backend
```

Backfill (existing SQLite chunks are NOT copied automatically):
```
# dry-run first (default); refuses --execute unless pgvector is active
python scripts/backfill_pgvector.py            # dry-run: counts what would move
python scripts/backfill_pgvector.py --execute  # writes rag_chunks
```
Re-ingesting a document also writes to whichever backend is active, so new docs
populate `rag_chunks` without the backfill.

**Verify:** `/api/admin/platform/health` shows `vector_backend.active=pgvector`;
a RAG query on a backfilled document returns the same top results as before;
check the backfill log for `skipped` counts (skips mean a dim mismatch — go back
to Stage 0.3). The `search_chunks` SQLite fallback (fix A) covers any document
not yet in `rag_chunks`, so retrieval degrades gracefully, never to empty.

**Rollback:** `RAG_VECTOR_BACKEND=sqlite_json` (or unset) + restart. The SQLite
store is untouched by pgvector mode, so rollback is immediate and lossless; the
`rag_chunks` table can be left in place or dropped later.

---

## Full rollback (panic path)

Revert in reverse order; each is independent:
```
# env flags in /etc/lexamplify/backend.env -> all 0 / sqlite_json, restart backend
RAG_VECTOR_BACKEND=sqlite_json
AI_OTEL_ENABLED=0
AI_CIRCUIT_BREAKER_ENABLED=0
AI_DLQ_ENABLED=0
sudo systemctl disable --now lexamplify-celery
sudo systemctl restart lexamplify-backend
```
If the code itself must go: redeploy the previous `release/founder-testing`
commit via CI (push the revert) — no data migration to unwind.

---

## Open questions for the founder before step F

- Is Redis actually provisioned on the box with auth (`REDIS_URL` set)? Gates
  B/C/D and the DLQ endpoint.
- Is there an OTLP collector to point OTel at (the Grafana Cloud sink), or should
  OTel stay off for now?
- Is the Supabase `vector` extension enabled, and does the app's DB role have
  rights to create it / the `rag_chunks` table?
- Confirm you want these on the live founder-testing box rather than a staging
  slot, given live testing is in progress.
