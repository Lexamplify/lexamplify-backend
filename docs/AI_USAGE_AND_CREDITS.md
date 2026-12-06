# AI usage visibility (3 levels) + credit system

Design note for the feature that sits ON TOP of the existing per-call metering
spine (`utils/ai_events.py` -> `ai_events` table) and the firm/team/member org
model (`lpms_firms` / `lpms_members` / `teams` / `team_memberships`). Everything
here is additive, flag-gated and reversible: with the new flags left at their
defaults, and `AI_EVENTS_ENABLED=0`, behaviour is byte-identical to before.

Privacy is unchanged: metadata only. No prompt text, completion text, or
document content is read or stored by anything in this feature. The usage views
aggregate token COUNTS and estimated cost; the credit ledger stores token counts
and a signed credit delta per call. Nothing else.

## 1. Three-level usage views

Read-only aggregation over `ai_events`, joined to the practice org model. All
three endpoints live on the Practice blueprint (`/api/practice`, see
`routes/lpms_usage.py`) and are gated with `perm="manage_team"` -- the existing
Senior-Advocate / firm-owner permission (`utils/lpms_store.permissions`). The
aggregation SQL lives in `utils/ai_usage.py` so it is unit-testable without HTTP.

`ai_events`, `lpms_members`, `teams` and `team_memberships` all live in the same
physical store (`instance/database.db`; Postgres via pg_compat in production),
so the join is direct -- no cross-database question.

Hierarchy mapping (documented defaults, since the brief flagged this as a place
to pick a sensible default rather than block):

- `ai_events.user_id` is the user-account id. It maps to a member via
  `lpms_members.user_id`. A view scoped to firm F counts only events whose
  `user_id` is an **active member of F**. Events from users with no membership
  in F are excluded from F's totals (they belong to another firm, or to a
  non-practice account).
- ORG level = the whole firm: totals (calls, tokens, est cost, avg latency),
  `by_model`, `by_day` over a rolling window (default 30 days, `?days=` 1..365).
- TEAM level = grouped by `teams`. Teams are keyed by `owner_user_id` +
  `team_memberships(user_id)`, **not** by `firm_id` (that is the schema as it
  exists). So a firm's team usage is computed as: for the firm's active-member
  user_ids, join `team_memberships` -> `teams`, and aggregate each team's
  members' events. A member on several teams contributes to each of them (so the
  per-team numbers can sum to more than the ORG total -- this is intended and
  noted in the payload as `overlaps: true`). Members on no team are grouped under
  a synthetic `{"team_id": null, "team_name": "(No team)"}` bucket.
- INDIVIDUAL level = per member of the firm: one row per **active** member with
  their totals, zero-filled for members with no activity in the window.

Scoping is consistent across all three levels: an event counts toward firm F only
when its `user_id` is an active member of F. So the ORG total equals the sum of
member totals, and a removed member's historical usage is simply not attributed
to the current roster. TEAM totals can exceed the ORG total only because of the
multi-team overlap noted above (`overlaps: true`), never because of extra rows.

## 2. Credit system + free-trial cap

A soft, auditable credit ledger, firm-scoped, decremented as AI is consumed.

### Table: `ai_credit_ledger`

One signed row per event (consumption) plus allocation/adjustment rows:

| column        | meaning                                                        |
|---------------|----------------------------------------------------------------|
| id            | PK                                                              |
| firm_id       | the firm charged / allocated                                   |
| created_at    | ISO-8601 UTC text (sorts chronologically, like `ai_events`)    |
| kind          | `allocation` \| `consume` \| `adjustment`                      |
| credits       | signed REAL: + grants, - consumes                              |
| reason        | short text (`free_trial`, `ai_call`, ...)                      |
| ai_event_id   | the `ai_events.id` this consume row mirrors (nullable)         |
| model         | model id for a consume row (nullable, metadata only)           |
| tokens        | total_tokens for a consume row (nullable)                      |

Balance(firm) = `COALESCE(SUM(credits), 0)`. Allocation = sum of positive rows;
consumed = `-sum of negative rows`. Indexed on `firm_id` and
`(firm_id, created_at)`.

### Decrement rule (tokens -> credits), configurable in `model_config.py`

`model_config.credits_for(model, prompt_tokens, completion_tokens, total_tokens)`
returns `total_tokens / CREDITS_TOKENS_PER_CREDIT`. Default
`CREDITS_TOKENS_PER_CREDIT = 1000` -> **1 credit per 1,000 tokens**. Fractional
credits are kept (rounded to 4 dp) so the running balance is exact. The rule is
one function so a per-model or per-call-count scheme can replace it later without
touching the hook.

### Where the decrement happens

In the single choke point `utils/ai_events.record_ai_event(...)`, after the
`ai_events` row is written, we call `utils.ai_credits.record_consumption(...)`
best-effort (never raises). Because `llm_client.completion()` and the raw-SDK
`ai_events.meter()` context manager both funnel through `record_ai_event`, every
metered call is covered by one hook. The consume row carries the `ai_events.id`
(via `lastrowid`) so ledger and telemetry reconcile.

The firm charged is resolved from `ai_events.user_id` via
`lpms_members` (the caller's active membership; current practice first). If no
firm resolves (non-practice account), no ledger row is written -- there is no
firm to charge. Documented default.

### Free-trial cap

A firm with no `allocation` row yet is treated as free-trial: the first time it
consumes (or its balance is read), one `allocation` row of `CREDITS_FREE_TRIAL`
(default **1000 credits** = 1,000,000 tokens at the default rate) is seeded with
reason `free_trial`. Paid top-ups are additional `allocation`/`adjustment` rows
(no mutation endpoint is added in this change; top-ups are ledger inserts).

### Enforcement -- OBSERVE-FIRST, default off

`utils.ai_credits.block_reason(user_id)` returns a reason string when the firm's
balance is exhausted, else None. It is consulted from
`utils.ai_budget.ai_block_reason(...)` at **lowest precedence** (after kill
switch > spike > per-user daily budget), so every route already decorated with
`@enforce_ai_budget` (today: the four AI routes in `routes/ai_routes.py`) gains
credit enforcement with no new wiring. Broader coverage = add the existing
decorator to more routes later.

Two flags, mirroring the `AI_EVENTS_ENABLED` / `ACCESS_ENFORCE` precedent:

- `CREDITS_ENABLED` (default **on**) -- gates ledger writes and reads. Off =>
  no ledger rows, no balance, `block_reason` always None. The ledger table is a
  new side table; writing to it changes no existing behaviour, so default-on is
  safe and lets usage accrue from day one.
- `CREDITS_ENFORCE` (default **off**) -- gates the actual block. Off => a firm
  past its allocation is **not** blocked; instead a `credits_would_block[OBSERVE]`
  line is logged (greppable), so the real-world block list can be watched before
  the flag is flipped. On => the AI request is refused with a clear 402-style
  error (`code: "ai_credits"`, HTTP 402).

So shipping is a no-op on the request path until `CREDITS_ENFORCE=1`.

### Credit visibility

`GET /api/practice/usage/credits` (perm `manage_team`) returns
`{allocation, consumed, balance, free_trial, enforcing, ...}` for the firm, and
the usage UI surfaces it.

## Flags summary

| flag                      | default | effect                                             |
|---------------------------|---------|----------------------------------------------------|
| `AI_EVENTS_ENABLED`       | on      | existing; off => no metering, so no decrement either |
| `CREDITS_ENABLED`         | on      | ledger writes/reads; off => credit system inert    |
| `CREDITS_ENFORCE`         | off     | block when exhausted; off => observe + log only    |
| `CREDITS_TOKENS_PER_CREDIT` | 1000  | tokens per credit (decrement rule)                 |
| `CREDITS_FREE_TRIAL`      | 1000    | free-trial allocation (credits) seeded per firm    |

## Files

- `utils/ai_usage.py` -- new; 3-level aggregation (read-only, metadata only).
- `utils/ai_credits.py` -- new; ledger DDL, decrement, free-trial seed, balance,
  observe-first enforcement.
- `utils/model_config.py` -- `credits_for(...)` decrement rule + env knobs.
- `utils/ai_events.py` -- one best-effort call to `ai_credits.record_consumption`.
- `utils/ai_budget.py` -- `ai_block_reason` also consults `ai_credits.block_reason`.
- `routes/lpms_usage.py` -- new; `/usage/org|teams|members|credits` (manage_team).
- `routes/lpms_routes.py` -- register the new module.
- `app.py` -- bootstrap `ai_credit_ledger` (pg + sqlite branches).
- `frontend/src/pages/Settings.jsx` -- new "AI usage" tab (lx-* style).
- `tests/test_ai_credits.py`, `tests/test_ai_usage.py` -- functional tests.
