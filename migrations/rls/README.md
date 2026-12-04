# Row-Level Security rollout (Phase 2)

RLS is a **defense-in-depth backstop** under the app-level access control in
`utils/access.py`. The app's own firm/owner filters stay the primary control;
RLS makes a *missed* filter fail closed at the database.

## The one thing that makes this work
The app connects to Postgres as **one pooled role**, authorized by its own
Flask JWT — the DB can't see who's asking. So the caller's identity is pushed
into the GUC **`app.user_id`** (+ `app.workspace_id` / `app.firm_id`), and every
policy reads it as `NULLIF(current_setting('app.user_id', true), '')::int`
(empty → NULL → fail closed; never `''::int`).

### Two injectors, one GUC — pick one at cutover
The identity reaches that GUC by **one of two** mechanisms; both set the same
`app.user_id`, so the policies here work with either:
- **Session-GUC (default):** `utils/pg_compat.py` calls `set_config('app.user_id', …)`
  on every pooled-connection checkout, reading `utils/request_identity.py`.
  Requires the **session pooler** (a session GUC must outlive the statement).
- **`SET LOCAL` per transaction:** `utils/rls.py` (flag `RLS_ENABLED`, default OFF,
  fail-open, **not wired into `app.py`**) attaches a SQLAlchemy `begin` listener
  that issues `SET LOCAL app.user_id = <uid>` per transaction. Because `SET LOCAL`
  is transaction-scoped it is correct on Supabase's **transaction pooler (:6543)** —
  the pooler prod runs today — so it avoids a pooler switch at cutover. Same GUC,
  same policies. See `docs/RLS.md`.

## Why applying the SQL is safe before cutover
While the app connects as the Supabase **superuser** `postgres`, RLS is
**bypassed** (FORCE included). Enabling RLS + policies changes nothing for the
running app. Enforcement begins only when `DATABASE_URL` is pointed at the
non-superuser `app_rls` role — a separate, deliberate step.

## Rollout order (cleanest tenancy key first, weakest last)
1. `clauses`  — owner_user_id INT NOT NULL  ← **001 (canary)**
2. `saved_drafts` / `draft_sessions` — owner/user_id NOT NULL
3. `matters`  — owner_user_id (+ workspace_id, team_id)
4. `clients`  — owner_user_id (nullable)
5. `calendar_events` — owner_user_id **TEXT** (no ::int cast — per-table predicate)
6. `case_vault` — user_id nullable + is_public carve-out (read wider than write)
7. `dms_docs` — workspace_id only (no owner); child tables none → EXISTS joins  ← **003 (cutover prep)**
8. `time_entries` — **no owner column** → scope via workspace_id / join clients. **Last.**

Additional owner-keyed tables (**004**, policies defined but **NOT** auto-enabled):
`draft_versions`, `letterheads`, `teams`, `tracked_cases` (TEXT), `invoices` (TEXT),
`contract_analyses` (TEXT), `vault_folders`, `chat_history`, `document_chunks`.
004 defines policies only — enable each deliberately per its Section B (it must run
**after** 003, and enabling `chat_history`/`contract_analyses` reverses 003's DISABLE
of them, intentionally, once verified).

Each step: `ENABLE` + `FORCE` RLS, add policies, validate as `app_rls`, then move on.
(001–003 enable inline, inert under the bypassing `postgres` superuser; 004 leaves
ENABLE commented so applying it changes nothing until a deliberate per-table step.)

## Apply + validate (per step)
1. Create the role once (set a real password; keep it out of git):
   `CREATE ROLE app_rls LOGIN PASSWORD '…' NOBYPASSRLS;`
   Put the session-pooler connection string in env `DATABASE_URL_RLS`.
2. Run the step's `.sql` as `postgres` (Supabase SQL editor).
3. `python migrations/rls/validate_rls.py` — connects as `app_rls`, sets the
   GUCs manually, and asserts a user sees only their own rows and cross-tenant
   reads/writes are blocked. **Red = do not proceed; green = next table.**

## ⚠ Cutover blocker: Supabase default-deny RLS on ~40 tables
Supabase enabled `ROW LEVEL SECURITY` with **zero policies** on most `public`
tables at creation (`teams`, `team_members`, `team_memberships`, `workspaces`,
`workspace_members`, `users`, the whole `lpms_*` family, `tasks`, `vault_*`,
`tracked_cases`, …). With the current `postgres` role this is invisible — it
has `rolbypassrls=True`. But `app_rls` does **not** bypass, and *RLS-enabled +
no-policy = deny all rows*. So the moment the app connects as `app_rls`, every
such table returns nothing / rejects every write and the app breaks.

Therefore **cutover-prep is mandatory**: for every table `app_rls` must touch
that does NOT yet have tenant policies, either (a) write policies, or (b)
`ALTER TABLE <t> DISABLE ROW LEVEL SECURITY` to return it to app-level-only
(the status quo). Plan: DISABLE on the non-sensitive / infra / shared tables
(auth infra, rosters, join tables we haven't modelled) and keep policy-backed
RLS on the owner/firm data tables. A join-policy also needs its referenced
table readable by `app_rls` (e.g. the `matters` team carve-out required a
SELECT policy on `team_memberships`).

## Cutover (after all key tables pass)
Point the app's `DATABASE_URL` at `app_rls` via the **session pooler**, keep a
privileged role only for migrations/DDL/background workers (which run with no
request identity → NULL GUCs → RLS would hide everything). Leave the app-level
filters in place — this is a backstop, not a replacement.

## Kill-switch
Per table: `ALTER TABLE <t> DISABLE ROW LEVEL SECURITY;`
Global: revert `DATABASE_URL` to the `postgres` role. Either restores pre-RLS
behavior instantly with no code change.
