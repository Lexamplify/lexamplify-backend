# Row-Level Security (RLS) — flag-gated, one coherent track

Database-layer tenant isolation as **defense-in-depth** under the app-level
checks in `utils/access.py`. A forgotten `WHERE owner_user_id = ?` in a route
today can leak another advocate's rows; with RLS policies in force, Postgres
itself returns **zero rows** for data the caller doesn't own — the miss fails
**closed** at the DB.

Everything here is **OFF by default, not deployed, and reversible.** Applying
the SQL changes nothing while the app connects as the Supabase superuser
`postgres` (it bypasses RLS); enforcement begins only at a deliberate cutover.

> **One track, one GUC.** There is a single RLS design. Its policies live in
> `migrations/rls/` (the canonical, role-based track with its own `README.md`,
> rollout order, `validate_rls.py`, and cutover plan). They all read the GUC
> **`app.user_id`**. This doc covers the shared contract and the per-request
> identity plumbing in `utils/rls.py`; the `migrations/rls/README.md` is the
> operational runbook. Read both.

---

## How the caller's identity reaches the database

The app connects through a pooled role, so Postgres can't tell who is asking.
The caller's user id is pushed into the GUC `app.user_id`, which every policy
reads as `owner_col = NULLIF(current_setting('app.user_id', true), '')::int`
(empty string → `NULL` → no rows → **fail closed**; TEXT owner columns compare
without the `::int` cast). There are **two injectors**, and they set the **same**
GUC, so the one set of policies works with either — pick one at cutover:

| Injector | Mechanism | Pooler | Status |
|----------|-----------|--------|--------|
| `utils/pg_compat.py` | `set_config('app.user_id', …)` on every connection **checkout** (session GUC) | **Session** pooler | In use for the compat path |
| `utils/rls.py` | SQLAlchemy `begin` listener issues `SET LOCAL app.user_id = <uid>` per **transaction** | **Transaction** pooler (:6543) | Flag-gated, **not wired** |

`utils/rls.py` exists because prod runs the Supabase **transaction pooler**
(:6543). `SET LOCAL` is transaction-scoped — it clears automatically at
COMMIT/ROLLBACK, so a pooled connection can't leak one request's identity into
the next — which is exactly the shape the transaction pooler needs. Using it
avoids switching to the session pooler at cutover. The user id comes from
`utils/request_identity.get_identity()` (the same contextvar `pg_compat` reads),
falling back to the Flask-JWT identity; no identity (background worker) → GUC
unset → policies see `NULL` → **no rows**.

`utils/rls.py` is **flag-gated by `RLS_ENABLED` (default OFF)** and **fail-open**
(never raises — not when disabled, not on SQLite, not on any driver error). It
is **not** wired into `app.py`; wiring is the step below.

---

## Nothing is live until ALL of these are true

1. `RLS_ENABLED=1` in the backend env, **and**
2. `utils.rls.install()` is wired into `create_app()` (one line, below), **and**
3. a `migrations/rls/*.sql` step has been applied **and** its tables `ENABLE`d, **and**
4. `DATABASE_URL` points at a **NOBYPASSRLS** role (e.g. `app_rls`).

Undo any one to revert. (Step 2/1 only govern the `utils/rls.py` injector; the
`pg_compat` injector needs neither — it already sets `app.user_id`.)

### Wiring `utils/rls.py` (you add this — `app.py` is NOT edited here)
In `create_app()`, right after `sqlalchemy_db.init_app(app)` (~line 1328):

```python
    from utils import rls
    rls.install()        # no-op unless RLS_ENABLED=1; PG-only; never raises
```

`install()` with no argument attaches a `begin` listener to the base SQLAlchemy
`Engine` class — it fires for every engine but does nothing unless the
transaction's dialect is PostgreSQL, so SQLite dev/test is unaffected and no app
context is needed at wiring time. To scope it to the app's engine, call
`rls.install(sqlalchemy_db)` from inside an app context.

> The SQLAlchemy `begin` listener covers queries through the **SQLAlchemy
> engine**. Most legacy tenant tables are reached through the raw-sqlite →
> `pg_compat` path, which already sets `app.user_id` on checkout. Both drive the
> same GUC, so coverage is additive — but at cutover choose one pooler mode
> (session for pg_compat, transaction for `SET LOCAL`) and keep it consistent.

---

## Policies & rollout

The policies and the full safe-enable runbook live in **`migrations/rls/`**:

- `001_rls_role_and_clauses.sql` — the `app_rls` NOBYPASSRLS role + the `clauses` canary.
- `002_rls_core_tables.sql` — `saved_drafts`, `draft_sessions`, `matters` (team-aware), `clients`, `calendar_events` (TEXT), `case_vault` (is_public carve-out), `time_entries`, `team_memberships`.
- `003_cutover_prep.sql` — `dms_docs`; **DISABLE**s RLS on ~75 policy-less tables so `app_rls` can run the app (Supabase's default-deny blocker).
- `004_additional_owner_tables.sql` — `draft_versions`, `letterheads`, `teams`, `tracked_cases` (TEXT), `invoices` (TEXT), `contract_analyses` (TEXT), `vault_folders`, `chat_history`, `document_chunks`. **Defines policies only** (ENABLE commented); run **after** 003.
- `validate_rls.py` — connects as `app_rls`, sets the GUCs, asserts cross-tenant reads/writes are blocked. **Red = do not proceed.**

Enabling is **one table at a time, verified between each** (a wrong policy on an
enabled table can lock out every row). See `migrations/rls/README.md` for the
per-step apply/validate/rollback runbook and the Supabase-specific notes
(`rolbypassrls`, `FORCE`, session vs transaction pooler, default-deny cutover).

---

## Tests

`tests/test_rls.py` proves the `utils/rls.py` plumbing (flag parsing, the
`app.user_id` GUC, `SET LOCAL` issued iff enabled + Postgres, fail-open on
SQLite / driver errors, idempotent `install()`), and — **only** when a Postgres
test DB is reachable (`TEST_DATABASE_URL`) — spins up a temp table + policy and
proves the GUC actually restricts rows. Without a Postgres DB that last test
skips; the plumbing tests always run.

---

## Rollback

- **Fastest (kill-switch):** `RLS_ENABLED=off` (stops the `SET LOCAL` injector) or
  `ALTER TABLE <t> DISABLE ROW LEVEL SECURITY;` per table — policies stay defined but inert.
- **Global:** revert `DATABASE_URL` to the `postgres` (bypass) role — restores
  pre-RLS behavior instantly, no code change.
- **Full removal:** DISABLE then `DROP POLICY` (Section C of each migration).
