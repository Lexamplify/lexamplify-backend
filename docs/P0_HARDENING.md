# P0 Hardening — change record & enable steps

Branch: `feat/p0-hardening` (NOT deployed). All changes are additive and reversible.
Built 2026-12-04. Scope: the three P0 items from `HARDENING_ROADMAP.md`.

---

## 1. Durable async jobs

**Problem (root cause found).** Contract analysis ran fire-and-forget in the one
gunicorn worker and was lost on restart. The reason Celery (which would make it
durable) never actually ran in prod: `CELERY_BROKER_URL` was unset, so Celery
defaulted to a password-less `redis://localhost:6379/0` that cannot connect to
the auth-required Redis — so `_celery_worker_alive()` always said "no worker"
and every job took the in-process fallback.

**Changes (code):**
- `app.py` — Celery broker/result now default to the same `REDIS_URL` (auth
  included) the rest of the app uses; explicit `CELERY_BROKER_URL` still wins.
- `celery_app.py` — restart durability: `task_acks_late=True`,
  `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`,
  `broker_transport_options.visibility_timeout=3600`, and soft/hard time limits
  (`ANALYSIS_HARD_LIMIT_SECONDS`, default 1200 / +120). Net effect: a worker
  restart (deploy / OOM / crash) **re-queues and resumes** the in-flight task
  instead of losing it. A task that merely fails or times out is acked normally
  (no poison-redelivery loop).
- `deploy/aws/lexamplify-celery.service` — the worker systemd unit.

**No app behaviour change until a worker is started.** The app already detects a
live worker and falls back safely, so this is zero-risk to the running web app.

**Enable in prod (when ready):**
```
# On the box, as the deploy user:
cd /opt/lexamplify && git fetch origin && git checkout feat/p0-hardening   # or after merge, release/founder-testing
sudo cp deploy/aws/lexamplify-celery.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lexamplify-celery
systemctl status lexamplify-celery          # should be active (running)
journalctl -u lexamplify-celery -f          # watch it pick up jobs
```
No new env is required — the worker reuses `REDIS_URL`. Verify with a test
analysis: the app should now route to Celery (not the thread fallback), and an
analysis started just before `sudo systemctl restart lexamplify-celery` should
resume rather than fail with "server restarted".

**Rollback:** `sudo systemctl disable --now lexamplify-celery`. The app reverts
to the in-process fallback automatically.

---

## 2. Tenant isolation / IDOR

**Audit result.** The backend is already tenant-scoped nearly everywhere
(per-route owner/firm/ACL checks). The one class not fully covered was the
opaque-job-id endpoints, which the cross-tenant walk never reaches (it probes
integer ids 1..6, not `local_*`/UUID job ids). The contract endpoints' Celery
branches already had an ownership gate (earlier Phase-1 fix) but it **failed
open** when no ownership record was on file; the library headnote stream had no
gate at all.

**Changes (code):**
- `routes/contract_routes.py` — new `_owns_tracked_job()` (strict, FAIL-CLOSED).
  `/api/contract/stream/<job_id>` and `/analysis-status/<job_id>` Celery branches
  now deny a job id with no ownership record (was: allowed). Local `local_*`
  branch unchanged (keeps its startup-grace semantics).
- `routes/library_routes.py` — `/api/library/<id>/generate-headnote` now records
  ownership on dispatch; `/api/library/headnote/stream/<job_id>` gates on it
  (FAIL-CLOSED), checked before the worker-reachable branch so it can't leak
  existence via a 503/404 timing difference.

**Acceptance:** new `tests/test_job_id_idor.py` (4 tests, passing) proves B
cannot read A's contract/headnote job by id and that unknown/owner-less ids are
denied. Existing `tests/test_cross_tenant_walk.py` still passes (no regression).

---

## 3. Secrets hygiene

**Posture (audited — already good):**
- No secrets committed to the repo; `.gitignore` covers `.env`, `*.env`, etc.
  (only the public API-base `frontend/.env.production` is intentionally tracked).
- `/etc/lexamplify/backend.env` on the box is `-rw------- root:root` (600).

**Remaining — rotation (owner action; needs provider access):** rotate any
long-lived API keys/tokens in `backend.env` that have been in use for a while or
may have been exposed in logs/history, then update the file and restart. For
each: generate a new key at the provider, replace the value in `backend.env`
(keep a timestamped `.bak`), `sudo systemctl restart lexamplify-backend`, then
revoke the old key. Priority order: anything that can spend money (AI provider
keys, payment keys) or grant account access (JWT secret — rotating it signs
everyone out, so do it in a maintenance window), then the rest.
