# LexAmplify — Remaining Work & Improvement Register

_As of 2026-12-03, immediately after deploying commit `77b107c` (Phase-1 security + §20 AI-gateway metering + cleanup) live to app.lexamplify.com. This register is the "what's left and what can be improved" sweep across authorization, reliability/CI, the AI layer, frontend, and docs. It supersedes the open-items list in `LEXAMPLIFY_AUDIT_2026-12-03.md` for tracking purposes._

Severity: **High** (fix soon), **Med** (schedule), **Low** (opportunistic). Effort: **S** (<½ day), **M** (1–2 days), **L** (multi-day).

---

## 0. Already shipped (for context — not "remaining")

- **Security:** both cross-firm IDORs closed (calendar synopsis, clearance-memo list); document-deletion propagation (`utils/doc_purge.py`); DPDP cookie-consent banner + `/api/consent`.
- **AI gateway leg 1:** per-call metadata-only metering (`utils/ai_events.py`, `AI_EVENTS_ENABLED`), every LLM path instrumented incl. 3 streaming sites, centralized model IDs (byte-identical defaults), admin endpoint `GET /api/admin/ai-usage`.
- **Cleanup:** dead `rag_server/`, root scripts, root Netlify config removed; `processed_documents.txt` untracked.

The authorization posture is **more mature than the original audit framing implied**: across all 41 route files, id-by-request reads/writes are consistently firm- or owner-scoped (LPMS `Env`, vault `_vault_access_ok`, matter `_get_matter_or_404`, DMS `access_level`, owner-table read-then-verify). No open cross-firm IDORs remain, and no secrets are committed.

---

## 1. Reliability & Deployment — HIGHEST PRIORITY

The deploy path itself is the most urgent problem: **right now every push to `release/founder-testing` fails to auto-deploy**, which is why 77b107c had to be shipped by hand.

| Sev | Item | Where | Problem | Fix | Effort |
|---|---|---|---|---|---|
| **High** | CI deploy gate broken — Trivy | `.github/workflows/deploy-ec2.yml:87,103` | `aquasecurity/trivy-action@0.28.0` is an invalid/yanked tag → `security` job dies in 3s → `deploy` never runs. | Pin to a current valid `trivy-action` release. | S |
| **High** | CI deploy gate broken — test timeout | `deploy-ec2.yml:31-73` | The `test` job runs ~1,180 tests single-process and overruns the 30-min `timeout-minutes` kill. Root cause (measured): **per-test setup rebuilds the whole app via `create_app()`** (473 routes + all DDL bootstraps + module reloads) at **3–7 s each**, function-scoped; `pytest-xdist` is installed but unused. | (1) Add `-n auto` to the pytest command (near-zero risk, likely drops under 30 min immediately). (2) Session/module-scope the app fixture and reset table *data* between tests instead of rebuilding. (3) Skip idempotent DDL re-checks under `TESTING`. | S then M |
| **High** | Pre-existing test failures | `tests/` | Even with time, the gate would fail on red tests. Confirmed: `tests/agent/test_feature_tools.py::test_save_and_list_drafts`, `tests/agent/test_phase5.py::test_planner_rejects_forward_dependency` (both fail on parent commits too). _Full inventory pending the running full-suite pass — see Appendix A._ | Triage each: fix the behavior or correct the stale expectation; only `--deselect` genuine known-flakes with a comment. | M |
| **Med** | Sentry init crashes (caught) | `utils/observability.py:72` | `init_sentry` passes `profiles_sample_rate`, which the installed `sentry_sdk` rejects (`TypeError: Unknown option`). Caught in `app.py` ("observability init skipped") so boot continues — but **Sentry is silently off in prod.** | Remove/rename the option to match the installed `sentry_sdk`, or pin a compatible version; verify Sentry actually initializes. | S |
| **Med** | Single-box SPOF | prod EC2 | One EC2 box, gunicorn **1 worker × 6 gthreads**, Caddy + static dist + RDS all on one host. Any deploy restart is a ~6 s outage; box loss = full outage. | Raise worker count; medium-term, the audit's multi-AZ/ALB path (deferred §5). | M |
| **Med** | Split-brain SQLite store | `instance/dms_hub.db` | The DMS hub uses a separate on-disk SQLite (FTS5) that bypasses the Postgres shim — not on RDS, lost on box replacement, not backed up with the DB. | Fold into RDS (Postgres FTS/`pg_trgm`) or document + back up the file explicitly. | M |
| **Low** | Best-effort jobs can drop work silently | `utils/job_store.py`, threading fallback | Celery-optional with an in-process `threading.Thread` fallback and file-JSON queue; a crash between steps can lose a job with no dead-letter. | Add a visible failed-job state + retry/alert. | M |

---

## 2. AI governance & cost — metering ships, nothing enforces

The observability leg is sound (privacy-correct, streaming captured, prices mostly right). The gap: **nothing yet acts on the data.**

| Sev | Item | Where | Problem | Fix | Effort |
|---|---|---|---|---|---|
| **High** | No budget cap / kill switch; heaviest route ungoverned | `routes/ai_routes.py:248` (`/api/ai/rag-chat`), also `:60,:101,:372` | The highest-cost endpoint has **neither a rate limit nor a quota gate**. A runaway client or leaked key burns tokens with no ceiling. | `utils/ai_budget.py`: per-user daily `SUM(est_cost_usd)` from `ai_events` (index exists) vs an env per-plan cap (default off); 402/429 over cap. Global `AI_KILL_SWITCH` checked in `llm_client.completion()`. Wire `gate_ai()` + per-user `@limiter.limit` onto the 4 AI routes. | M |
| **High** | No cost-spike circuit breaker | new | Metering only observes a spike after the fact (cf. Sociovia `GuardrailConfig`). | Rolling last-N-min `SUM(est_cost_usd)` vs threshold → trip an in-process breaker (503 + one alert). | M |
| **High** | No-train / ZDR posture unaddressed in code | `utils/llm_client.py:18-19` | Confidential legal text goes straight to `api.groq.com` / `api.openai.com` with no retention/no-train contract expressed anywhere (metering itself is correctly metadata-only). Compliance gap for a legal product. | Env `AI_PROVIDER_ZDR`, a startup assertion that no prompt/response text is persisted, OpenAI org-level ZDR, and a short `docs/AI_DATA_POSTURE.md` the Security page can cite. | S |
| **Med** | Cost mislabel on OpenAI-only boxes | `utils/llm_client.py:180`; `rag_pipeline.py:56-72` | When only `OPENAI_API_KEY` is set, `gpt-4o-mini` answers but the meter records the **groq** id + price → skews the dashboard this leg feeds. | Record the resolved provider model actually called. | S |
| **Med** | Embedding egress entirely unmetered | `utils/rag_pipeline.py:176,180` | `litellm.embedding(...)` on every ingest chunk + every search query writes **no** `ai_events` row and uses hardcoded ids. Real recurring spend invisible. | `model_config.embedding_models()` + prices; wrap both calls in `ai_events.meter("rag.embed", ...)`. | S |
| **Med** | Suspect `qwen` fallback id + guessed price | `model_config.py:78,139`; `llm_client.py:27` | `groq/qwen/qwen3.6-27b` is not a recognizable Groq catalog id (likely a dead fallback); its `_PRICES` entry is a guess. Other prices verified correct. | Verify live against `GET /openai/v1/models`; replace with a real model or drop it; fix the price. | S |
| **Med** | No admin UI for AI usage | `routes/admin_routes.py:474` | `/api/admin/ai-usage` returns totals/by_model/by_day/top_users but nothing renders it. | `AdminAIUsage.jsx` (or a card in `AdminAnalytics.jsx`) reusing `admin/charts.jsx`, `?days=` selector. | S |
| **Low** | Guard-test allowlist carries comment-only entries | `tests/test_no_hardcoded_models.py` | 6 files remain in `ALLOWED_TODAY` only because `MODEL_RE` matches model names in **comments** — real centralization debt is smaller. | Reword the comments then shrink the list, or strip comments before matching. | S |

---

## 3. Authorization hardening — close the structural gap

No open IDORs today, but isolation is enforced per-handler by convention, not by one layer.

| Sev | Item | Where | Problem | Fix | Effort |
|---|---|---|---|---|---|
| **High** | Central header gate is inert (observe + fail-open) | `app.py:1219,1871-1906` | `WORKSPACE_HEADER_AUTHZ` defaults to `observe` (log-only); the gate also only fires on the `X-Workspace-Id` **header**, while `request_workspace_id()` also accepts it from query/body (bypass), and fails **open** on exceptions. | After confirming observe logs are clean, set `WORKSPACE_HEADER_AUTHZ=enforce`; normalize workspace-id resolution to one helper covering query/body; decide fail-open vs fail-closed deliberately. | S→M |
| **High** | Central `@requires` guard adopted by ~0 routes | `utils/access.py`, `utils/workspace_access.py:155` | The per-resource guard and `requires_workspace` are applied to zero routes — one forgotten scope reintroduces the IDOR class. | Incrementally apply `@requires(RESOURCE, action, id_param=...)` to id-bearing **DELETE/SHARE** handlers first, as belt-and-suspenders. | L |
| **Med** | Two `can_access` functions | `utils/access.py:266` vs `utils/workspace_access.py:113` | Resource-aware vs workspace-only `can_access` coexist; easy to import the weaker one (`routes/agent_routes.py:13` does). | Rename the workspace-only one (`can_access_workspace`); converge new code on the resource-aware module. | S |
| **Med** | Autonomous agent authorizes at workspace granularity only | `routes/agent_routes.py:23-31` | `_ctx()` checks only workspace access, and workspace is optional (check skipped when absent); per-resource authz delegated to each tool, unverified. | Verify every agent tool enforces `uid`/firm ownership; require a resolved workspace; route tool access through `utils.access.can_access`. | M |
| **Low** | `'read'` action fails closed silently | `utils/access.py:41-42,275` | Valid actions are `{view,edit,delete,share,create,manage}`; a natural `'read'` denies everyone with no error. | Alias `read`→`view`, or raise/log on unknown action. | S |
| **Low** | `_can_vault_doc` ignores folder shares | `utils/access.py:226-240` | If adopted as the vault guard it would 404 legitimately shared docs (sharing enforced elsewhere). | Fold `document_vault_shares`/team-share resolution in before promoting it. | M |

---

## 4. Data-protection / compliance

| Sev | Item | Where | Problem | Fix | Effort |
|---|---|---|---|---|---|
| **High** | No DPDP account/firm data-erasure endpoint | absent; helper at `utils/doc_purge.py:43` | Admin console can only suspend/revoke/change-plan/impersonate — never delete or purge a subject's data. Right-to-erasure cannot be honored. | Authenticated erasure endpoint enumerating every owner/firm-scoped table (`case_vault`, `saved_drafts`, `letterheads`, `clauses`, `matters`, `invoices`, `tracked_cases`, `ip_assets`, `contract_analyses`, `lpms_*`, `dms_*`, `consent`), calling `purge_document_derived_data()` per doc, with an audit record. | L |

---

## 5. Cleanup & documentation

| Sev | Item | Where | Problem | Fix | Effort |
|---|---|---|---|---|---|
| **Med** | Stale infra docs | `README.md`, `DEPLOY.md`, `docs/GO_LIVE.md`, `docs/DEPLOY_STEPS.md`, `docs/RENDER_ENV_CHECKLIST.md` | All still describe **Neon + Render**; prod is **EC2 + RDS + Caddy**. Misleading during an incident ("snapshot in Neon"). | Rewrite to real infra; add the manual-deploy + broken-CI note. | M |
| **Med** | Dead feature wired to deleted sidecar | `frontend/src/components/VaultView.jsx:8,1434,1443,2279` | Library search + citation resolver call `VITE_RAG_SERVER_URL` = the deleted `rag_server`. Guarded + never set in the build, so already dead/off in prod (not a regression). | Rebuild against the live backend, or remove the dead paths + env. | M |
| **Low** | Dead frontend router | `frontend/src/AppRouter.jsx` | Confirmed dead (`main.jsx` renders `<App/>`; imported only by one test; `App.jsx:144` calls it dead). | Delete it + its test import. | S |
| **Low** | FE vendor chunk 994 KB | FE build | Single oversized chunk (build warns). | Code-split via dynamic `import()` / `manualChunks`. | S |
| **Low** | Netlify/Vercel leftovers | `frontend/netlify.toml`, `frontend/vercel.json`, `frontend/netlify/edge-functions/` | Separate staging-proxy config left in place. | Remove if the netlify staging site is dead. | S |

---

## 6. Deferred big-architecture (intentionally NOT now — needs a maintenance window)

Out of scope while the founder is live-testing; plan a window:
- RAG → pgvector (retire the separate vector/Chroma pieces).
- Row-Level Security (RLS) in Postgres as the real tenant boundary (makes §3 enforced at the DB).
- Async hardening (Celery/Redis as the real queue; retire the threading fallback).
- AWS multi-AZ RDS + ALB + Redis + S3 for blobs (retires the single-box SPOF and the `instance/dms_hub.db` split-brain).

---

## 7. Recommended first sprint (quick, high-value, low-risk)

1. **Fix the CI gate** — valid Trivy tag + `-n auto` + Sentry option + deselect/triage red tests. Restores safe auto-deploy. (§1)
2. **AI kill switch + per-user budget cap** (default off) + wire the 4 ungoverned AI routes. (§2)
3. **`WORKSPACE_HEADER_AUTHZ=enforce`** after an observe-log check + fix the query/body bypass. (§3)
4. **Admin AI-usage UI** + fix the cost mislabel + meter embeddings. (§2)
5. **DPDP erasure endpoint.** (§4)
6. **Doc refresh + delete `AppRouter.jsx`.** (§5)

---

## Appendix A — Full failing-test inventory

_To be completed from the full-suite run now in progress (collected 1,180 tests). Confirmed so far: `tests/agent/test_feature_tools.py::test_save_and_list_drafts`, `tests/agent/test_phase5.py::test_planner_rejects_forward_dependency`. The complete list + per-test error lines will be appended so the §1 test-triage item is fully scoped._
