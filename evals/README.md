# LexAmplify eval harness

A dependency-light, in-repo evaluation harness for the AI features (contract
analysis, headnotes, conflict checks, calendar parsing, drafting). No Promptfoo
(Node) or Ragas (heavy deps): just PyYAML + stdlib, so it runs in the same Python
CI as everything else.

## What it does

- **Golden suites** (`evals/suites/*.yaml`) — representative inputs + the expected
  output shape, with deterministic **assertions** (contains / regex / json / length
  / latency; see `harness.py` for the full list).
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

`tests/test_evals_harness.py` runs every shipped suite offline and asserts it
passes its own gate — so a tightened assertion that a stub can't satisfy is caught
in CI immediately.

## Wiring into CI (later, opt-in)

The offline self-test already runs via pytest. To add an **online** gate, add a
separate, key-gated job (not the default test job) that runs
`python -m evals.run_evals --online` and fails the build on a non-zero exit. Keep
it off the hot path so normal CI stays free and deterministic.

## Privacy

Suites must not contain real client/matter content. Keep inputs synthetic. The
online adapter records only metadata (provider, model, token counts) in the
report — never prompt/response text beyond the model's own returned output.
