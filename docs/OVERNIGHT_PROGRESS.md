# LexAmplify — Overnight Improvement Log

_Autonomous overnight work session started 2026-12-03 (late IST), target run until ~10:30 IST. Governed by `docs/LEXAMPLIFY_REMAINING_WORK.md`. Founder is live-testing — safety rules in force._

## Operating discipline
- Deploy only additive / verified / reversible changes, manually per wave.
- Sharp-edged features (budget caps, kill switch, auth enforcement) ship FLAG-OFF (dark).
- Structural/irreversible work (RLS, pgvector, async rewrite, schema migrations) is BUILT on branches, NOT deployed — left for review + a maintenance window.
- Every backend deploy tagged; frontend keeps `dist.old`. Rollback always one command.
- Prod deploys go via manual SSH (`ssh -i ~/Downloads/sociovia-key.pem`), each verified.

## Baseline (already live)
- `77b107c` — Phase-1 security (2 IDORs, deletion propagation), cookie consent, §20 AI metering, cleanup. Verified live.

## Wave log

### Wave A — launched (building in parallel, worktree-isolated)
- [ ] **CI gate fix** (`feat/ci-gate-fix`) — valid Trivy tag + `-n auto` + Sentry `profiles_sample_rate` + triage red tests. Restores test-gated deploy. (me; test triage pending full-suite list)
- [ ] **AI guardrails, FLAG-OFF** (`feat/ai-guardrails`) — `utils/ai_budget.py`: per-user daily cost cap + global kill switch + spike breaker, all default-off; wiring for the 4 AI routes handed back.
- [ ] **DPDP erasure endpoint, DRY-RUN default** (`feat/dpdp-erasure`) — `routes/erasure_routes.py` admin-auth, enumerate owner/firm tables, purge per doc, audit record.
- [ ] **AI metering fixes** (`feat/ai-metering-fixes`) — cost mislabel on OpenAI-only, meter embeddings, `qwen` id/price, `model_config.embedding_models()`.
- [ ] **Frontend + docs** (`feat/fe-docs-cleanup`) — Admin AI-usage UI, delete dead `AppRouter.jsx`, VaultView dead rag_server paths, FE chunk-split, refresh stale Neon/Render docs.

_Status updates appended below as waves complete._

### Log
- **Wave A dispatched.** 4 builders in isolated worktrees (ai-guardrails, dpdp-erasure, ai-metering-fixes, fe-docs-cleanup) + reliability agent finishing the full test-suite run.
- **CI gate fix (`feat/ci-gate-fix`, committed):** Trivy pinned `0.28.0`→`0.35.0` (valid tag); `pytest-xdist` added to CI deps; Sentry `init_sentry` hardened (omit `profiles_sample_rate` when 0, retry-without on TypeError) — fixes Sentry silently-off in prod. `-n auto --dist loadscope` added to the test command but HELD: must validate on the full suite (parallelism can surface shared-state failures) + triage the pre-existing red tests before finalizing. Awaiting reliability agent's full failing-test list.
- **AI guardrails (`feat/ai-guardrails` @ b1a1dd91): DONE + independently verified.** `utils/ai_budget.py` — per-user daily cap + global kill switch + 15-min spike breaker; all env-flag-gated, DEFAULT OFF, DB-read-only, best-effort, fail-open. Verified: no flags → no-op even with a $9999 row; configured → blocks (429/503); DB error → fails open (stays available). Deploy-ready dark. Wiring (`@enforce_ai_budget` below `@jwt_required()` on /summarize, /chat, /rag-chat, /simulate) to be applied during integration.
- **DPDP erasure (`feat/dpdp-erasure` @ 1fc8921d): DONE + verified.** `routes/erasure_routes.py` — `POST /api/admin/erase-subject`, `@admin_required`, two-key destructive gate (`dry_run=false` AND `confirm==str(user_id)`), dry-run default, scopes user|firm_owned, anonymizes audit trail + users row, per-doc `purge_document_derived_data`. 5 tests incl. dry-run (DB byte-identical) + real-run (correct cascade) + 404. Safe (dry-run default). Needs app.py registration (handed back).
- **AI metering fixes (`feat/ai-metering-fixes` @ c67156dd): DONE + verified.** Cost-mislabel fixed (records resolved `used_model`, e.g. gpt-4o-mini, not the groq chain id); embeddings now metered via `model_config.embedding_models()` + `ai_events.meter("rag.embed")`; `qwen3.6-27b` left in place but flagged in-code (unverifiable without a live catalog call). 19 tests pass; behavior-preserving.
- Note: `isolation: worktree` rooted off the Sociovia primary dir; builders correctly re-created worktrees off `lexamplify-src` (branches live in lexamplify-src's git, visible from the main checkout).

### Wave A — INTEGRATED (branch `integration/overnight-wave-a`, NOT deployed)
Built on `release/founder-testing` baseline (77b107c). All merges conflict-free (changed files fully disjoint).
- `621cbf79` ci-gate-fix (Trivy tag, parallel tests HELD, Sentry init) + docs.
- merged `feat/ai-guardrails`, `feat/ai-metering-fixes`, `feat/dpdp-erasure`.
- `4164b806` central wiring: `erasure_bp` registered in app.py (NOT public); `@enforce_ai_budget` below `@jwt_required()` on /summarize,/chat,/rag-chat,/simulate.
- **Verified on the integrated tree:** py_compile clean; `create_app()` boots; erase-subject + all 4 AI routes registered; `ai_block_reason` default-off (None, no flags).
- **Closed a test-coverage gap the builders left** (both shipped enforcement code with NO committed tests):
  - `8c7a1663` `tests/test_erasure_endpoint.py` — 28 assertions: `_is_false` fail-safe parser, 401/403 auth, dry-run default, two-key gate, admin-target `confirm_admin`, tombstone persistence, 400s.
  - `cc434fc4` `tests/test_ai_budget.py` — 21 assertions: default-off guarantee, each guard, kill>spike>budget precedence, fail-open, 429/503 mapping, decorator both ways.
  - Targeted suite on integration tree: metering + no-hardcoded-models + vault-delete + erasure + ai-budget = **55 green**.
- **FE/docs builder folded in** (`feat/fe-docs-cleanup`, 2 commits off baseline): merged clean (FE+docs, disjoint from backend). Adds `/admin/ai-usage` read-only console (Slate Pro tokens, no green/gradients), deletes dead `AppRouter.jsx`, documents retired rag_server in VaultView, vendor chunk-split (killed the 994 kB `vendor` chunk + the >500 kB build warning), and refreshes deploy docs Neon→RDS / Render→EC2. **Frontend build green on the integrated tree** (`✓ built in 2.71s`, no chunk warning). FE vitest: 201 pass / 3 fail — all pre-existing palette-literal failures in files it never touched (present at baseline 77b107ca); FE tests are not in the backend CI deploy gate.
### Reliability audit landed — findings reshaped the plan
The read-only full-suite investigation (two 30-min runs) found the full suite is RED even serially (24 failed + 10 errors) — but **none is a Wave A regression**; all pre-existing at the live baseline (stale snapshots, shared-DB test isolation, xdist path-portability, 2 known agent-engine fails, email-503s). So **CI cannot be made green tonight** and a clean-green push-to-release is not possible → deploy must be **manual SSH**. It also surfaced a deploy hazard (unpinned `pip install` on the box → non-deterministic, how sentry-sdk hit 3.x) and HIGH prod risks (fire-and-forget job loss, `dms_hub.db` outside RDS backups, `workers=1`).

### Acted on (SAFE, test/CI-only — all on integration branch, nothing deployed)
- `246d59dd` **CI correction**: my earlier Trivy `0.35.0` was ALSO invalid — tags are v-prefixed (verified via GitHub API) → `v0.36.0` on both steps. Added `pytest-timeout` + `--timeout=120 --timeout-method=signal` + deselected the SSE-walk hang; timeout 30→45; honest comment that the suite needs cleanup before it gates.
- `b166cd10` **route snapshot**: regenerated (was long stale — ~30 already-live routes + my erase route; purely additive, no drops) + updated staleness counts (public 22, signed-in 442). 2 tests green.
- `9698c995` **path portability**: anchored `session_regressions` source reads to repo root → 27 pass serially AND under `-n auto` (were FileNotFound under xdist — the dominant parallel-only failure cause).

### DEPLOY DECISION: staged, NOT auto-shipped — handed to founder
Rationale: CI can't vet it (red for pre-existing reasons) → manual SSH + prod restart; unattended unpinned `pip install` on a live box is a real risk; Wave A is flag-off (near-zero visible upside tonight). Everything verified + a one-command runbook + prioritized decisions are in **`docs/WAVE_A_DEPLOY_READINESS.md`** (read first). Founder triggers the deploy when awake to verify.
- Verification at handoff: backend targeted suite **76 green**; `create_app()` boots; guardrails default-off; frontend build green.
- NOT auto-changed (founder's call / maintenance window): the 3 HIGH prod reliability items, dep pinning, the real auth-gate envelope inconsistency, the shared-DB test-isolation refactor. All catalogued in the readiness doc + `LEXAMPLIFY_REMAINING_WORK.md`.

### Test-health pass — done vs deliberately left
- DONE (safe, verified, committed): route snapshot regenerate (`b166cd10`), `session_regressions` path portability for xdist (`9698c995`), `test_analysis_resilience` `_LIVE_JOBS`→`LOCAL_JOBS`/`scale_cache` refactor-drift (`e0bb0b55`).
- LEFT for a focused session (interpretive — would risk masking a regression if done blind):
  - ~~`test_chat_history_table.py` (2 of 3)~~ **DONE (`f48d75b1`)**: repurposed `..._has_chat_history_with_the_right_schema` (dropped the rotted `BASELINE_TABLES` whole-set pin; kept the real schema guard incl. the workspace-scoping `workspace_id` col + `ix_chat_history_ws` index) and `..._ddl_is_well_formed` (DDL read from `utils/schema_bootstrap.bootstrap_core_schema`; index regex tightened to `ON chat_history`). The 3rd (`test_ai_chat_writes_one_row...`) is the R1 isolation bug below — left failing.
  - **Shared-DB test isolation (R1) — ROOT CAUSE PINNED.** Concrete repro: `test_chat_history_table.py::test_ai_chat_writes_one_row_and_assistant_chat_does_not` PASSES alone, FAILS in-suite ("no such table: chat_history"). Mechanism: `tests/helpers_app.make_app` points SQLAlchemy at `tmp_path/t.db` but the raw `_conn()`/`utils.legacy_sqlite_shim` opens `lex_assistant.db` **relative to CWD** and binds that path **process-globally on first use**; a later test's `monkeypatch.chdir(new tmp_path)` does NOT re-point it, so `create_app()` bootstraps `chat_history` into the PRIOR test's `lex_assistant.db` and the current test reads an empty one. Fix: make the shim re-resolve its path per app/test (or add a reset hook called in `make_app`, alongside the existing `tenancy.reset_cache()`). This same process-global binding is the root of the serial outbox 12-vs-3 leak, the `test_app_vault_patch` empty-registry errors, and the parallel collisions — fixing it unblocks full `-n auto` and lets the two long-standing deselects be dropped. Broad core-infra change → deferred for review, not done blind overnight.
    - **ATTEMPTED the "reset hook in `make_app`" shape (2026-12-04) — PROVEN INSUFFICIENT, reverted.** Added `legacy_sqlite_shim.reset()` (test-only: restore real `sqlite3.connect`, clear `_installed`/`_target_path`) called from `make_app` beside `tenancy.reset_cache()`. It fixed `test_ai_chat` BUT regressed `test_erasure_endpoint.py` in-suite (3 fail: `no such table: workspaces`, `'anonymize'!='anonymized'`). Reason: a `make_app`-only reset un-installs the shim out from under the differently-scoped `real` fixture (from `test_vault_workspace`) that's still alive in the same process → shifts the contamination, doesn't remove it. **Reverted cleanly** (tree back to `0d4e775e`). KEY PROOF: `pytest test_chat_history_table.py test_erasure_endpoint.py` fails the SAME 3 tests *after* the revert → R1 is confirmed **pre-existing**, not a Wave A regression. Correct fix is holistic, not a `make_app` hook: the shim keeps ONE process-global target path while MULTIPLE apps (vault `real` + `make_app` apps) are alive per process — a single-target shim fundamentally can't serve two DBs at once. Real fix options: (a) shim resolves target per-connect from the current Flask app config instead of a cached global; (b) all test apps share one DB path; (c) `--forked`/`--dist loadfile` process isolation per test file. All are a focused refactor with suite-wide blast radius → founder/review call, still not done blind.
  - Schema-bootstrap gaps on the SQLite test path (`case_vault`/`chat_history` absent in a few vault/chat tests).
  - ~~COVERAGE GAP on the destructive erasure path: firm_owned cascade untested.~~ **CLOSED (`60ad663e`)**: `test_firm_owned_erasure_cascades_only_the_victims_firms` seeds a victim-owned firm/workspace/case/client AND a bystander's identical set (via the endpoint's own `_access._conn`), asserts dry-run plans only the victim's firms + deletes nothing, and a confirmed real run cascades the victim's set to zero with the bystander's untouched. 29/29 in the file. (Also confirmed registration's auto firm-bootstrap is correctly swept.)
  - REAL (not test) bugs to fix in code, surfaced as failing tests — not masked: admin routes answer `403 {"error":"Unauthorized"}` instead of `401 AUTH_REQUIRED`; `GET /api/auth/plan` treated as public but gate 401s it; oversize-upload 413 guard not firing (verify prod `MAX_CONTENT_LENGTH`).

### Night's net: `integration/overnight-wave-a` = 19 commits ahead of live, fully built+verified, staged for a founder-triggered one-wave deploy. Boundary of safe autonomous work reached; remaining items need founder decisions or review.
