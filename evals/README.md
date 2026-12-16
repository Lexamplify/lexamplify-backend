# LexAmplify eval harness

A dependency-light, in-repo evaluation harness for the AI features (contract
analysis, headnotes, conflict checks, calendar parsing, drafting). No Promptfoo
(Node) or Ragas (heavy deps): just PyYAML + stdlib, so it runs in the same Python
CI as everything else.

## What it does

- **Golden suites** (`evals/suites/*.yaml`) — representative inputs + the expected
  output shape, with deterministic **assertions** (contains / regex / json /
  json_path / length / latency; see `harness.py` for the full list). Today's
  suites: `legal_smoke` (cross-feature smoke), `contract_analysis` (analyzer
  JSON shape, missing-clause detection, quote grounding, key dates),
  `headnotes_citations` (grounded + concise headnotes, no fabricated cites,
  citator Green/Yellow/Red), and `conflict_calendar_intent` (conflict-check
  JSON shape, calendar NL→JSON parse, intent routing).
- **Quality gate** — the runner exits non-zero when the pass rate falls below the
  threshold (`--min-pass-rate`, else the suite's `min_pass_rate`, else 0.8). That
  exit code is what a CI job keys on.
- **Two modes**:
  - **offline** (default) — deterministic stubs, zero spend, zero flakiness. Runs
    in CI and proves the harness + suites + gate work.
  - **online** (`--online`) — calls the real model via the single egress
    (`utils/llm_client.completion`). Requires `GROQ_API_KEY` or `OPENAI_API_KEY`;
    refused otherwise so a CI run can never bill.

## Run it

```bash
python -m evals.run_evals                                   # all suites, offline
python -m evals.run_evals evals/suites/legal_smoke.yaml     # one suite
python -m evals.run_evals --online --min-pass-rate 0.9      # real model + strict gate
python -m evals.run_evals --json report.json                # machine-readable report
```

## Add a case

Append to a suite (or add a new `*.yaml`):

```yaml
- id: my_case
  feature: chat                 # passed to completion(_feature=...) online
  messages:                     # used online
    - role: user
      content: "..."
  stub_output: "..."            # the golden/expected text (offline)
  assert:
    - { type: icontains, value: "Section 138" }
    - { type: not_contains, value: "As an AI" }
```

For nested/typed JSON (conflict status, a findings count, a parsed event_type),
use `json_path` — a dotted path (dict keys + integer list indices) plus ONE
optional comparator:

```yaml
    - { type: json_path, path: status, equals: "clear" }        # ==
    - { type: json_path, path: findings, min_count: 1 }         # len(list) >= n
    - { type: json_path, path: "findings.0.level", contains: conflict }
    - { type: json_path, path: event_type }                     # just assert it exists
```

`tests/test_evals_harness.py` runs every shipped suite offline and asserts it
passes its own gate — so a tightened assertion that a stub can't satisfy is caught
in CI immediately.

## Wiring into CI

**Offline gate (always on).** `.github/workflows/backend-ci.yml` has an
`evals-offline` job: an isolated, `pyyaml`-only runner that executes
`python -m evals.run_evals` on every push/PR and fails the build on a non-zero
exit (pass rate below gate). It installs no app runtime deps, so it is fast and
fully deterministic. The pytest self-test in `tests/test_evals_harness.py` still
guards the harness + every shipped suite independently.

**Online gate (opt-in, manual / nightly).** `.github/workflows/evals-online.yml`
runs the same suites `--online` against real models. It is `workflow_dispatch`-
triggered (Actions → *evals-online* → *Run workflow*) and intentionally kept off
push/PR, since it spends tokens and is non-deterministic. It is **inert until a
provider key secret is configured** — the runner refuses `--online` (exit 2)
without one, and the workflow's guard step fails loudly first.

To enable it, add a repo secret under **Settings → Secrets and variables →
Actions**:

- `AI_GATEWAY_KEY` — preferred: the LexAmplify AI gateway key. The gateway is
  OpenAI-wire-compatible, so the workflow exposes it to the egress
  (`utils/llm_client.py`) *as* `OPENAI_API_KEY`.
- `OPENAI_API_KEY` or `GROQ_API_KEY` — a direct provider key the egress also
  accepts.

No real key value is ever written into a workflow file; the secret is referenced
by name only. Once a key is set, uncomment the `schedule:` block in
`evals-online.yml` to run it nightly. Locally:

```bash
OPENAI_API_KEY=sk-... python -m evals.run_evals --online --min-pass-rate 0.9
```

## Langfuse (Evaluation Layer -> Traces & Scores) — opt-in, inert by default

The architecture's "Evaluation Layer -> Langfuse (Traces & Scores)" leg is wired
as an **optional, flag-off** observability sink (`utils/langfuse_client.py`). When
enabled it does two things, both best-effort:

- **Traces (generations)** — a Langfuse *generation* per metered LLM call. The
  hook lives in the single metering seam `utils/ai_events.record_ai_event`, so
  **every** metered call is covered: `utils/llm_client.completion()` and the
  raw-SDK `utils/ai_events.meter()` context manager alike.
- **Scores** — when `python -m evals.run_evals` finishes, each case's pass/fail
  (`eval.case` = 1/0), each suite's `eval.suite.pass_rate`, and the overall
  `eval.overall.pass_rate` are pushed as Langfuse scores.

**It is OFF by default and inert unless you opt in.** With the flag off, keys
unset, or the optional `langfuse` package not installed, every call is a complete
no-op that never raises — metering and eval behaviour are byte-identical to a
build without it. The dependency is **lazy**: `langfuse` is imported inside the
functions, never at module top or app boot (this app has a memory-pressure
history).

To enable (local `.env` or the box `/etc/lexamplify/backend.env`, then restart):

```bash
pip install langfuse                      # optional dep — NOT in requirements.txt
LANGFUSE_ENABLED=1
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://cloud.langfuse.com  # optional; SDK default used if unset
```

To disable/roll back: unset `LANGFUSE_ENABLED` (or set it to `0`). No code change.

**What gets sent — METADATA ONLY (ZDR/DPDP-critical).** Same discipline as
`utils/ai_events.py` and `utils/otel.py`. Generations carry only: feature, model,
provider, token COUNTS, latency, outcome. Scores carry only suite/case ids and the
run mode. **The prompt text, completion text, document content, and matter data
are NEVER sent** — the payload builders have no field for them, and
`tests/test_langfuse_integration.py` asserts the payload shape stays metadata-only
(and that disabled / no-keys / package-absent are all safe no-ops).

## Privacy

Suites must not contain real client/matter content. Keep inputs synthetic. The
online adapter records only metadata (provider, model, token counts) in the
report — never prompt/response text beyond the model's own returned output.
