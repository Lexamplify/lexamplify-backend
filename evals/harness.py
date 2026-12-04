"""
evals/harness.py
----------------
The scoring core of the LexAmplify eval harness: a small, dependency-light set of
deterministic assertions run against a model's output. No network, no AI — pure
functions over (output_text, latency_ms, meta) + an assertion spec, so the harness
itself is testable without spending a token.

An assertion is a dict: {"type": <name>, ...args}. `check_all(assertions, result)`
returns (passed: bool, details: list[dict]) where each detail says which assertion
passed/failed and why — enough for a human to read the eval report.

Supported assertion types (deterministic only — no LLM-graded assertions here, by
design: those cost money and are nondeterministic; add them as a separate online
layer later if needed):
  contains            {"value": "...", "ignore_case": bool=False}
  not_contains        {"value": "...", "ignore_case": bool=False}
  icontains           alias for contains with ignore_case=True
  regex               {"pattern": "...", "flags": "i"?}
  not_regex           {"pattern": "...", "flags": "i"?}
  equals              {"value": "..."}  (trimmed, case-sensitive)
  json_valid          output parses as JSON
  json_has_keys       {"keys": [...]}   output is a JSON object with these top-level keys
  min_length          {"value": n}      len(output) >= n
  max_length          {"value": n}      len(output) <= n
  max_latency_ms      {"value": n}      result.latency_ms <= n
  nonempty            output has non-whitespace content

Every assertion is best-effort: a malformed spec fails that one assertion with a
clear reason rather than raising, so one bad case never crashes a suite run.
"""
from __future__ import annotations

import re
import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class EvalResult:
    """What an adapter returns for one case."""
    output: str = ""
    latency_ms: int = 0
    meta: dict = field(default_factory=dict)
    error: str | None = None          # set when the adapter call itself failed


def _as_text(result: EvalResult) -> str:
    return result.output or ""


def _check_one(a: dict, result: EvalResult) -> tuple[bool, str]:
    try:
        t = str(a.get("type", "")).strip().lower()
        text = _as_text(result)

        if t in ("contains", "icontains"):
            val = str(a["value"])
            ic = a.get("ignore_case", t == "icontains")
            hay, needle = (text.lower(), val.lower()) if ic else (text, val)
            return (needle in hay, f"expected to contain {val!r}")
        if t == "not_contains":
            val = str(a["value"])
            ic = a.get("ignore_case", False)
            hay, needle = (text.lower(), val.lower()) if ic else (text, val)
            return (needle not in hay, f"expected NOT to contain {val!r}")
        if t in ("regex", "not_regex"):
            flags = re.IGNORECASE if "i" in str(a.get("flags", "")) else 0
            found = re.search(str(a["pattern"]), text, flags) is not None
            want = (t == "regex")
            return (found == want, f"expected {'a' if want else 'no'} match for /{a['pattern']}/")
        if t == "equals":
            return (text.strip() == str(a["value"]).strip(), "expected exact match")
        if t == "json_valid":
            try:
                json.loads(text)
                return (True, "valid JSON")
            except Exception as e:
                return (False, f"invalid JSON: {e}")
        if t == "json_has_keys":
            try:
                obj = json.loads(text)
            except Exception as e:
                return (False, f"invalid JSON: {e}")
            if not isinstance(obj, dict):
                return (False, "JSON is not an object")
            missing = [k for k in (a.get("keys") or []) if k not in obj]
            return (not missing, f"missing keys: {missing}" if missing else "all keys present")
        if t == "min_length":
            return (len(text) >= int(a["value"]), f"len {len(text)} < {a['value']}")
        if t == "max_length":
            return (len(text) <= int(a["value"]), f"len {len(text)} > {a['value']}")
        if t == "max_latency_ms":
            return (result.latency_ms <= int(a["value"]), f"latency {result.latency_ms}ms > {a['value']}ms")
        if t == "nonempty":
            return (bool(text.strip()), "expected non-empty output")
        return (False, f"unknown assertion type {t!r}")
    except Exception as e:
        return (False, f"assertion error: {e}")


def check_all(assertions: list[dict], result: EvalResult) -> tuple[bool, list[dict]]:
    """Run every assertion. A case passes only if ALL assertions pass. If the
    adapter call errored, the case fails without running assertions."""
    if result.error:
        return (False, [{"type": "adapter", "passed": False, "reason": f"adapter error: {result.error}"}])
    details = []
    all_passed = True
    for a in (assertions or []):
        ok, reason = _check_one(a, result)
        all_passed = all_passed and ok
        details.append({"type": a.get("type"), "passed": ok, "reason": reason})
    if not assertions:
        # A case with no assertions only checks the call succeeded + produced output.
        ok = bool(_as_text(result).strip())
        details.append({"type": "nonempty", "passed": ok, "reason": "no assertions; checked non-empty output"})
        all_passed = ok
    return (all_passed, details)
