"""
evals/run_evals.py
------------------
Load a golden suite (YAML), run each case through an adapter, score the
assertions, and apply a quality GATE: the run exits non-zero if the pass rate is
below the threshold. That exit code is what a CI job (or a human) keys on.

By default it runs OFFLINE (deterministic stubs) — safe and free, it validates the
harness + the suite structure + the gate. Pass --online to call the real model
(requires GROQ_API_KEY or OPENAI_API_KEY; refused otherwise so CI never bills).

Usage:
  python -m evals.run_evals                                  # all suites, offline
  python -m evals.run_evals evals/suites/legal_smoke.yaml    # one suite
  python -m evals.run_evals --online --min-pass-rate 0.9
  python -m evals.run_evals --json report.json               # machine-readable report

Suite YAML:
  name: legal_smoke
  description: ...
  min_pass_rate: 0.8            # optional per-suite gate (CLI --min-pass-rate wins)
  cases:
    - id: ...
      feature: ...
      stub_output: ...          # offline
      messages: [...]           # online
      assert: [ {type: contains, value: "..."} ]

This module is NOT collected by pytest (its name isn't test_*), so it never runs —
or bills — during a normal test/CI run. tests/test_evals_harness.py exercises the
scoring + an offline run deterministically.
"""
from __future__ import annotations

import os
import sys
import json
import glob
import argparse

import yaml

from evals.harness import check_all
from evals.adapters import get_adapter

_DEFAULT_GLOB = os.path.join(os.path.dirname(__file__), "suites", "*.yaml")
_DEFAULT_MIN_PASS_RATE = 0.8


def load_suite(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    data.setdefault("name", os.path.splitext(os.path.basename(path))[0])
    data.setdefault("cases", [])
    data["_path"] = path
    return data


def run_suite(suite: dict, adapter) -> dict:
    results = []
    passed = 0
    for case in suite.get("cases") or []:
        res = adapter.run(case)
        ok, details = check_all(case.get("assert") or [], res)
        passed += 1 if ok else 0
        results.append({
            "id": case.get("id", "?"),
            "feature": case.get("feature"),
            "passed": ok,
            "latency_ms": res.latency_ms,
            "error": res.error,
            "details": details,
            "meta": res.meta,
        })
    total = len(results)
    return {
        "suite": suite.get("name"),
        "path": suite.get("_path"),
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": (passed / total) if total else 1.0,
        "suite_min_pass_rate": suite.get("min_pass_rate"),
        "results": results,
    }


def _print_report(report: dict, gate: float) -> None:
    for r in report["suites"]:
        print(f"\n== {r['suite']}  ({r['passed']}/{r['total']} passed, "
              f"rate={r['pass_rate']:.0%})  [{r['path']}]")
        for c in r["results"]:
            mark = "PASS" if c["passed"] else "FAIL"
            extra = f"  ({c['error']})" if c.get("error") else ""
            print(f"  [{mark}] {c['id']}{extra}")
            if not c["passed"]:
                for d in c["details"]:
                    if not d["passed"]:
                        print(f"         - {d['type']}: {d['reason']}")
    print(f"\n-- overall: {report['passed']}/{report['total']} passed "
          f"(rate={report['pass_rate']:.0%}, gate={gate:.0%}) -> "
          f"{'OK' if report['ok'] else 'BELOW GATE'}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LexAmplify eval harness")
    ap.add_argument("suites", nargs="*", help="suite YAML paths (default: evals/suites/*.yaml)")
    ap.add_argument("--online", action="store_true", help="call the real model (needs a provider key)")
    ap.add_argument("--min-pass-rate", type=float, default=None, help="quality gate (default 0.8 or per-suite)")
    ap.add_argument("--json", dest="json_path", default=None, help="write a JSON report to this path")
    args = ap.parse_args(argv)

    mode = "online" if args.online else "offline"
    # The egress (utils.llm_client) authenticates with GROQ_API_KEY / OPENAI_API_KEY.
    # AI_GATEWAY_KEY is also accepted as a recognized name: CI exposes the gateway
    # secret to the egress by mapping it onto OPENAI_API_KEY (see evals-online.yml),
    # so if only AI_GATEWAY_KEY is set here we still go online rather than refuse.
    if args.online and not (os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY") or os.getenv("AI_GATEWAY_KEY")):
        print("refusing --online: no GROQ_API_KEY / OPENAI_API_KEY / AI_GATEWAY_KEY set "
              "(would bill nothing, produce only errors)", file=sys.stderr)
        return 2

    paths = args.suites or sorted(glob.glob(_DEFAULT_GLOB))
    if not paths:
        print("no suites found", file=sys.stderr)
        return 2

    adapter = get_adapter(mode)
    suite_reports = [run_suite(load_suite(p), adapter) for p in paths]

    total = sum(r["total"] for r in suite_reports)
    passed = sum(r["passed"] for r in suite_reports)
    # Gate precedence: CLI flag > the strictest per-suite gate > default.
    if args.min_pass_rate is not None:
        gate = args.min_pass_rate
    else:
        suite_gates = [r["suite_min_pass_rate"] for r in suite_reports if r["suite_min_pass_rate"] is not None]
        gate = max(suite_gates) if suite_gates else _DEFAULT_MIN_PASS_RATE
    overall_rate = (passed / total) if total else 1.0

    report = {
        "mode": mode,
        "gate": gate,
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": overall_rate,
        "ok": overall_rate >= gate,
        "suites": suite_reports,
    }
    _print_report(report, gate)

    # Evaluation layer -> Langfuse (Scores). Best-effort, flag-gated, and a
    # complete no-op when LANGFUSE_ENABLED is off / keys are unset / the optional
    # `langfuse` package is absent — so offline and CI behaviour is unchanged.
    # Pushes each case's pass/fail and the suite + overall pass rates as scores.
    # Metadata only (suite/case ids, mode) — never prompt/response text.
    try:
        from utils import langfuse_client
        langfuse_client.record_eval_report(report)
    except Exception:
        pass

    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"\nwrote JSON report -> {args.json_path}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
