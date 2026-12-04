# LexAmplify — Hardening Roadmap (As-Built → Target)

_Grounded against the codebase on 2026-12-04. Companion to the vision architecture diagram, which should be labelled "target architecture" — several of its boxes are not built yet (see "Not built" below)._

## Reality baseline

- **Runtime:** single `t4g.xlarge` EC2 (ap-south-1, acct 041904915011, no IAM role), Flask modular monolith behind Caddy, gunicorn on :8200.
- **Data:** Postgres on RDS (automated backups/PITR); Redis (live); Document Hub = **local SQLite** `instance/dms_hub.db` (now backed up nightly off-box to Google Drive).
- **Deploy:** manual SSH (`git reset --hard` + `systemctl restart`); CI deploy gate is red.

## Status legend
Live = in production. Partial = coded but not fully wired/running. Not built = vision only.

### Live
Application features (research, doc analysis, case law, contract review, Copilot); AI gateway core (fallback chains, `ai_events` token/cost metering, `ai_budget` token budgets + spike guardrails, model-ID centralization); Sentry errors + PII scrubber; Redis; RDS Postgres + PITR; Cloudflare Turnstile (forms); DPDP erasure endpoint; document offsite backup (Drive).

### Partial
Celery (coded in `celery_app.py`, not running in prod — jobs run fire-and-forget in the single gunicorn worker); RBAC/ABAC (`utils/access.py` Phase 1, not wired on every route); RAG pipeline (no managed vector store); Clerk OAuth (optional); Grafana/Loki (shared box, not LexAmplify dashboards); GitHub Actions + Trivy (deploy gate broken); feature flags (env vars, not Unleash); audit logs; analytics.

### Not built (in the vision diagram only)
Temporal; Qdrant/pgvector; DLQ/retries/priorities; S3 document storage w/ versioning+retention; eval harness (DeepEval/Ragas/Promptfoo) + quality gates; Langfuse; OpenTelemetry; Terraform; blue-green deploys; Unleash; edge WAF/DDoS/CDN; RLS tenant isolation; Secrets Manager/Vault; KMS; multi-region backup; defined RTO/RPO; auto-healing; mobile app.

---

## P0 — Now (correctness & security; founder is live-testing)

1. **Durable async jobs.** Contract analysis is fire-and-forget in the one gunicorn worker → lost on restart. Run real Celery workers (Redis broker already present) **or** a durable job store with restart-recovery; `routes/contract_routes.py` + `utils/job_store.py` + `utils/scale_cache.py` already model job state, so recovery is the gap. _Acceptance: a job survives a mid-run `systemctl restart` and resumes or fails cleanly with a client-visible status._ Effort: M.
2. **Finish tenant isolation.** No DB RLS; isolation is app-level. Wire `can_access`/`@requires` across every object-scoped route to close the IDOR class. _Acceptance: the cross-tenant walk test passes with zero leaks across all families._ Effort: M.
3. **Secrets hygiene.** Secrets live in plaintext `/etc/lexamplify/backend.env`; several pending rotation. Rotate, tighten file perms, begin migration to SSM Parameter Store / Secrets Manager (needs AWS-account-owner action). Effort: S→M.
4. **Backup assurance.** Document offsite backup is live (nightly → Google Drive, `/home/ubuntu/lex_dms_backup.sh`). Add a **monthly restore drill** and alert on `DRIVE_FAIL` in `backup.log`. Effort: S.

## P1 — Next (reliability & scale)

1. **Repair the CI deploy gate** so deploys stop being manual SSH (Trivy action tag must be v-prefixed; raise/again the test timeout). Removes a human-error outage source. Effort: S.
2. **Real edge protection.** Put Cloudflare (WAF + rate limiting + CDN) in front of `app.lexamplify.com`, not just Turnstile on forms. Effort: S→M.
3. **Documents → object storage.** Move the Document Hub off local SQLite to S3/R2 with versioning + lifecycle; supersedes the Drive interim. Needs a bucket + credentials in an account the firm controls. Effort: M.
4. **Observability depth.** LexAmplify-specific Grafana dashboards + alerts driven by the cost/latency/outcome already captured in `ai_events`. Effort: S.

## P2 — Platform maturity (the differentiator)

1. **Eval harness + quality gates.** Promptfoo/Ragas on golden datasets, gating deploys on thresholds. This is the "measurably better AI" promise made real — strategic, not just hygiene. Effort: M→L.
2. **RAG → pgvector / Qdrant** for retrieval quality and scale. Effort: M.
3. **Zero-downtime + IaC:** blue-green deploys, Terraform, defined RTO/RPO, multi-region backup. Effort: L.
4. **Managed flags & tracing:** Unleash, Langfuse/OTel; Temporal only if workflow complexity grows. Effort: L.

---

## Due-diligence note
Do not present the vision diagram as current state. Claims not yet true today: RLS tenant isolation, S3 document storage, multi-region backup/PITR for documents, Temporal workflows, the eval harness, and the edge WAF. They would surface in a security questionnaire or investor technical review.
