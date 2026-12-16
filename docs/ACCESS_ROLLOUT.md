# Central authorization rollout — observe first, enforce later

`utils/access.py` is the one place that answers "may user U do ACTION on
RESOURCE?" (`can_access`). It reuses the existing role/ownership rules and adds
the missing cross-firm guarantee, so it closes the IDOR class without changing
who can do what. The question is only ever **how to turn it on across dozens of
by-id routes without a wrong-deny outage**. The answer is the `guard` decorator
and one env flag.

## The two decorators

| Decorator | On deny | Use for |
|-----------|---------|---------|
| `@requires(type, action, id_param)` | **always 404** | a route you are ready to hard-enforce now |
| `@guard(type, action, id_param)` | **404 iff `ACCESS_ENFORCE=1`, else logs + proceeds** | rolling authorization across many routes safely |

Both run below `@jwt_required()`, both skip CORS `OPTIONS`, both fail closed on
no-identity / no-id. `guard` is the rollout tool: wiring it onto a route is a
**no-op for users** until the flag flips, so it can ship to prod immediately.

## The rollout, step by step

1. **Wire `@guard(...)` onto the by-id routes**, one blueprint at a time, matching
   the resource type + action + the URL id param. Example (already done):
   ```python
   @matter_bp.route('/api/matters/<int:matter_id>', methods=['GET', 'OPTIONS'])
   @jwt_required()
   @guard(MATTER, VIEW, id_param='matter_id')
   def get_matter(matter_id): ...
   ```
   Many of these routes already have a hand-rolled check (`_get_matter_or_404`,
   `_vault_access_ok`, …). `guard` in observe mode sits in front of it and
   **logs where `can_access` disagrees with the proven check** — which is exactly
   how you validate the central layer against years of battle-tested rules
   before trusting it.

2. **Deploy with the flag unset** (observe mode). Nothing changes for users.

3. **Watch the logs.** Every would-be denial logs one greppable line:
   ```
   access_denied[OBSERVE] uid=42 resource=matter#1337 action=view path=/api/matters/1337
   ```
   - A **false positive** (a legitimate user that `can_access` wrongly denies)
     means the central rule is stricter than the real one — fix `can_access`
     (or the resource's firm/ownership data) before enforcing.
   - A denial with **no matching hand-rolled 404** in the same request is a
     **real gap** the old check missed — a genuine IDOR the central layer closes.

4. **When the `OBSERVE` log is clean**, set **`ACCESS_ENFORCE=1`**. Every wired
   `guard` now returns 404 on deny (and still logs, tagged `ENFORCED`).

5. **Rollback is instant**: unset `ACCESS_ENFORCE` — back to log-only, no deploy.

## Flags

| Flag | Default | Effect |
|------|---------|--------|
| `ACCESS_ENFORCE` | off | `guard` denials become 404. Off = observe/log-only. |
| `RESOURCE_GRANTS_ENABLED` | on | the per-resource grant allow-override in `can_access` (see docs on granular access). Set `0` to disable grants entirely. |

## Wired so far

- `routes/matter_routes.py`: `GET /api/matters/<id>` (VIEW), `PATCH /api/matters/<id>` (EDIT).

## To wire next (by-id routes with a resolvable resource type)

- Vault docs → `@guard(VAULT_DOC, …, id_param=…)` on the `case_vault` by-id reads/writes.
- LPMS cases → `@guard(LPMS_CASE, …)` on the practice case by-id routes.
- Workspaces → `@guard(WORKSPACE, …)` on the per-client workspace by-id routes.
- Owner tables (clause, client, calendar_event, time_entry, ip_asset) → `@guard('<type>', …)`.

Add them the same way, keep the flag off, watch the `OBSERVE` log, then enforce
once per-blueprint confidence is there (the flag is global, so enforce only when
every wired route reads clean).
