# LexAmplify — Production Readiness Runbook

Status of the production-readiness checklist, split into what is **done in code**
(verified this audit), what needs **manual QA** (a human + real devices), and what
needs **ops action** (your environment and decisions). Infra reference:
EC2 `ubuntu@13.204.142.68`, Caddy serves `frontend/dist` and proxies `/api` to
gunicorn `:8200`, env at `/etc/lexamplify/backend.env`, CI auto-deploys on push to
`release/founder-testing`.

---

## 1. Done in code (verified this audit)

### Security & Auth
- Password hashing: werkzeug scrypt. Session expiry: 1h access / 30d refresh cookies.
- Server-side JWT validation; protected routes gated by `@jwt_required`.
- RBAC enforced backend-side; cross-user/cross-firm data isolation (IDOR audit).
- Restricted-case confidentiality fixed (lead + seniors only).
- Sessions revoked on logout **and** on password change/reset (`password_changed_at`).
- Session refresh CSRF fixed (`csrf_refresh_token`); "Remember me" now works.
- Constant-time login (no email enumeration by timing); async forgot-password email.
- Clerk bridge accepts only **verified** emails; optional `azp` origin allow-list.
- Logout CSRF-protected. OAuth state validated.
- Rate limiting on login / OTP / forgot-password / reset-password.
- Parameterized SQL (no injection); `sqlite3.Error` handler (locked/mismatch → 503 / clear 500).
- CORS allow-listed (never `*`); credentials only for validated origins.
- Security headers: `X-Content-Type-Options`, `X-Frame-Options: SAMEORIGIN`,
  `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security`, `Cache-Control: no-store` for `/api`.
- No secrets in frontend bundle (uses `VITE_` env + per-user config).
- XSS: `dangerouslySetInnerHTML` paths pass through `sanitizeHtml` (DOMPurify).
- SSRF: URL-fetches are domain-bounded (court roster / sci.gov.in), not user input.
- Error envelopes never leak internals (global `Exception` + `HTTPException` handlers).

### Backend / API & Data
- Null/malformed JSON body no longer 500s (`get_json(silent=True)`).
- Consistent error envelope with `code` + `request_id`.
- Single schema-bootstrap source (`init_db()` runs under gunicorn, not just `__main__`).
- Tenancy columns (`owner_user_id`, `workspace_id`) guaranteed at boot on `tracked_cases`,
  `invoices`, `clients` — closes two latent fresh-DB 500s.
- Transactions for critical writes; tenant isolation covered by tests.

### Frontend / UX
- Crash boundary (`ErrorBoundary`) around the route tree — no blank-screen on error.
- Offline / reconnecting indicator (`ConnectionBanner`, `navigator.onLine`).
- Real 404 page for unknown routes (was silently rendering Today).
- Honest loading / empty / error / disabled states across the CRUD pages.
- Inline per-field validation on signup, login, client/member forms.
- Dead controls removed or made honest ("Coming soon"); fake toggles removed.
- Editor autosaves to the server (cross-device, no silent localStorage-only loss).

---

## 2. Manual QA (needs a human + real devices)

Run these before a public launch; none can be code-verified.

- [ ] Cross-browser: Chrome, Firefox, Safari, Edge (latest).
- [ ] Mobile: real iOS Safari + Android Chrome; portrait/landscape; virtual keyboard
      does not hide form actions; safe-area insets.
- [ ] Zoom to 200% remains usable; no clipped/overlapping UI.
- [ ] Screen reader pass (NVDA or VoiceOver): form labels, error announcements,
      modal focus trap + focus return, logical tab order.
- [ ] Color-contrast audit (WCAG AA) — run Lighthouse or axe DevTools per page.
- [ ] Keyboard-only navigation of every primary flow.
- [ ] Load / stress test a **dedicated** box (not the shared prod box). A k6 harness
      exists at `deploy/aws/loadtest/`; see `deploy/aws/SCALE_READINESS.md`.
- [ ] Smoke test the critical flows end-to-end on prod: signup → create matter →
      draft → export; contract analyze; conflict check; invite teammate.

---

## 3. Ops action (your environment and decisions)

### 3.1 Rate-limit storage (A8) — make limits cluster-wide
Flask-Limiter is per-process without a shared store, so multi-worker gunicorn
weakens the login/OTP caps. Point it at the box's Redis:
```bash
# in /etc/lexamplify/backend.env
RATELIMIT_STORAGE_URI=redis://localhost:6379/1
```
Then restart gunicorn. Verify the limit holds across workers (hit /api/auth/login
past the cap from one client).

### 3.2 Dependency vulnerability scan
```bash
# frontend
cd frontend && npm audit --production
# backend
pip install pip-audit && pip-audit -r requirements.txt
```
Triage and patch high/critical findings.

### 3.3 Backups + restore drill
- Confirm automated backups of the SQLite DB(s) on the box: `instance/database.db`,
  the LPMS store, and `lex_assistant.db`.
- Actually restore a backup into a scratch dir and boot against it — an untested
  backup is not a backup.

### 3.4 Deployment rollback drill
- CI deploys on push to `release/founder-testing`. Document and test a rollback:
  `git revert <sha> && git push` (re-deploys the prior state), or redeploy a known-good
  commit. Time it once so you know the blast radius.

### 3.5 Monitoring + error reporting
- Confirm the Grafana Cloud / Prometheus / Loki stack is scraping this app
  (see the `grafana-cloud-monitoring` setup) and that error logs with `request_id`
  are searchable.
- Add an alert on 5xx rate and on gunicorn being down.

### 3.6 DNS / SSL / health
- Confirm `app.lexamplify.com` SSL (Caddy auto-TLS) and that HSTS is served.
- `GET /api/ping` and `/api/status` are the health endpoints — wire them into uptime
  monitoring.

### 3.7 Environments
- There is one prod box today. Consider a staging target before large changes.
  New columns/tables must go through the single bootstrap path in `create_app`
  (now unified) — never an ad-hoc `__main__`-only migration.

### 3.8 Secrets
- Confirm no secrets are committed (`.env` is gitignored). Rotate any key that was
  ever pasted into chat/logs. Secrets live only in `/etc/lexamplify/backend.env`.

---

## 4. Known accepted risks

- **Account existence on signup (A3):** register returns a distinct 409 for an
  existing email/phone. Fully closing this needs email-verification-gated signup,
  which would break the instant "under five minutes" onboarding. Accepted; bounded
  by the register rate limit.
