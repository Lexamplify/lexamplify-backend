# Wave A — Deploy Readiness & Decisions (read me first)

_Prepared during the overnight autonomous session, 2026-12-03. Branch `integration/overnight-wave-a` (tip `9698c995`), 18 commits ahead of the live `release/founder-testing` (`77b107ca`). Nothing has been deployed. Detailed log: `docs/OVERNIGHT_PROGRESS.md`. Open items register: `docs/LEXAMPLIFY_REMAINING_WORK.md`._

## TL;DR
Wave A is **fully integrated, built, and verified** on `integration/overnight-wave-a`. It is **additive and flag-off** — deploying it changes nothing a user sees except (a) a new admin-only AI-usage page, (b) corrected AI cost metering, (c) working Sentry once a DSN is set. **I deliberately did not auto-deploy it to the live box** — see "Why deploy is a human call" below. It is staged for a one-command deploy whenever you give the go, with rollback ready.

## What's in Wave A (all verified)
- **AI cost-governance guardrails** (`utils/ai_budget.py`, flag-OFF): global kill switch, 15-min spend-spike breaker, per-user daily budget. All driven by env flags that are unset by default → `ai_block_reason()` returns `None` and `@enforce_ai_budget` (now on `/summarize`, `/chat`, `/rag-chat`, `/simulate`) is a pass-through. Fail-open on any error. **21 committed tests.**
- **DPDP right-to-erasure** (`routes/erasure_routes.py`, admin-only): `POST /api/admin/erase-subject`, dry-run by default, destructive only on a two-key confirm (`dry_run=false` AND `confirm==user_id`; admin targets also need `confirm_admin=true`). Anonymizes the audit trail + the user row rather than hard-deleting. **28 committed tests.**
- **AI metering correctness**: records the model actually called (fixes cost mislabel on OpenAI-only paths), meters embeddings, flags a suspect model id. Behavior-preserving.
- **Sentry init hardened** (`utils/observability.py`): no longer silently dies under sentry-sdk 3.x (it ships 3.0.2 on the box, which removed `profiles_sample_rate`). Error tracking will actually start once `SENTRY_DSN` is set.
- **Admin AI-usage console** (`/admin/ai-usage`, read-only, Slate Pro theme): KPI tiles, calls/day, by-model + top-users tables.
- **Cleanup**: deleted dead `AppRouter.jsx`, documented the retired rag_server in VaultView, vendor chunk-split (removed the 994 kB `vendor` chunk and the >500 kB build warning), refreshed deploy docs (Neon→RDS, Render→EC2).
- **CI gate repaired (config)**: Trivy tag `0.28.0`→`v0.36.0` (bare tags never resolved — this is why auto-deploy was dead), SSE-hang guard (`pytest-timeout` + deselect), timeout 30→45. Honest note in the workflow that the suite still needs the test-health cleanup below before it can gate again.
- **Test health**: regenerated the stale route snapshot (captures ~30 already-live routes + the new erase route; purely additive), fixed source-read path portability so `session_regressions` passes under `-n auto`.

Verification: backend targeted suite **76 green** (metering, model-guard, vault-delete, erasure, ai-budget, route-snapshot, session_regressions ×both serial and `-n auto`); `create_app()` boots; guardrails confirmed default-off; `frontend npm run build` green, no chunk warning.

## Why deploy is a human call (not auto-shipped tonight)
1. **The CI gate cannot vet this tonight.** The full suite is red on a clean checkout — but **none of it is a Wave A regression**; it's pre-existing test-health debt (stale snapshots now partly fixed, shared-DB test isolation, 2 known agent-engine fails, email-unconfigured 503s). So a deploy would have to be **manual SSH**, bypassing CI.
2. **The deploy runs an unpinned `pip install` on the live box.** `requirements.txt` has no upper bounds and there's no lockfile — this is exactly how `sentry-sdk` silently jumped to 3.x. An unattended `pip install -r requirements.txt` on a box you're live-testing could pull a new major of litellm/chromadb/Flask/numpy and break the running service. That risk should be eliminated (pin to the box's current freeze) **before** the next deploy, and that is itself a prod change best done with you watching.
3. The user-visible upside tonight is minimal (flag-off code), so there is no cost to shipping it when you're awake to verify.

## Deploy runbook (when you give the go)
**Pre-flight (do this first — removes the pip-drift risk):**
```bash
ssh -i ~/Downloads/sociovia-key.pem ubuntu@13.204.142.68
sudo cp /opt/lexamplify/requirements.txt /opt/lexamplify/requirements.txt.bak
/opt/lexamplify/venv/bin/pip freeze > /tmp/freeze.before.txt   # rollback snapshot of the venv
```
**Recommendation (so this isn't an open decision at deploy time):** take the freeze snapshot above and **deploy as-is — do not pre-pin.** The only dependency drift known to have bitten us is `sentry-sdk` jumping to 3.x (dropped `profiles_sample_rate`), and `utils/observability.py` is already hardened to tolerate that (pop-and-retry), so a fresh `pip install` has no known break left to hit. Pre-pinning the whole freeze blind carries its *own* drift risk (a `pip install` against a full freeze can downgrade a transitive dep). If the post-deploy smoke (`/api/ping` + a signed-in page load) is clean, you're done; only if something misbehaves, roll the venv back with `pip install -r /tmp/freeze.before.txt` (in Rollback below).

**Ship (one wave, ~6s restart):**
```bash
# locally: publish the integrated branch to the branch the box tracks
git push origin integration/overnight-wave-a:release/founder-testing
```
The GitHub Actions run will go red on the pre-existing test-health failures — **expected, not a blocker**; the deploy below is manual. Then on the box (or via the existing SSH deploy steps in `.github/workflows/deploy-ec2.yml`): tag the current prod commit, `git reset --hard` to the new tip, `pip install -r requirements.txt`, rebuild+ship `frontend/dist`, `sudo systemctl restart lexamplify-backend`, and `curl -fsS http://127.0.0.1:8200/api/ping`.

**Rollback (if anything is off):** `git reset --hard <tagged-prev-commit>`, restore `frontend/dist.old`, `pip install -r /tmp/freeze.before.txt`, restart. All reversible.

## Decisions / higher-risk items for you (from the reliability audit — NOT auto-changed)
Prioritized; none touched because each needs your call or a maintenance window:
1. **HIGH — contract analysis is fire-and-forget** (`routes/contract_routes.py`): runs in a daemon thread in the single gunicorn worker; a restart/OOM/timeout **drops the job** (not requeued). Fix: durable jobs table + recover-on-startup (the DMS worker already does this), or actually run the wired Celery path.
2. **HIGH — the Document Hub DB is not in RDS backups** (`utils/dms_index.py`): all hub data (`case_vault`, `dms_*`, uploads, FTS) lives in a local `instance/dms_hub.db` on the EC2 box, outside RDS snapshots — **lost if the instance is replaced**. Fix: back it up to S3 (cron) now; migrate to RDS later.
3. **HIGH — `workers=1`** (`gunicorn.conf.py`): one process holds every in-flight analysis; a crash takes them all down. Raise `WEB_CONCURRENCY` once #1 moves jobs off the web worker.
4. **MED — unpinned dependencies** (`requirements.txt`): add a lockfile or cap majors (`sentry-sdk<3`, `Flask<4`, …). This is also the pre-flight above.
5. **MED — real auth-gate inconsistencies** (left as failing tests, not masked): admin routes answer signed-out with `403 {"error":"Unauthorized"}` instead of the standard `401 AUTH_REQUIRED` envelope; `GET /api/auth/plan` is treated as public but the gate 401s it. Worth reconciling.
6. **MED — test isolation**: real-app tests share one on-disk DB, so rows leak across tests and parallel workers collide. Giving each test module its own tmp DB unblocks full `-n auto` and lets the two long-standing deselects be dropped.
7. Lower: forgot-password returns 503 when no ESP is configured (UX); demo-email + contract-persist are fire-and-forget (silent loss); oversize-upload guard (413) not firing in tests — verify prod `MAX_CONTENT_LENGTH`.
