"""
evals/adapters.py
-----------------
Adapters turn one golden case into an EvalResult. Two are provided:

  OfflineAdapter  — deterministic, no network. Returns each case's own
                    `stub_output` (or a canned echo). Lets the harness + suites be
                    exercised in CI with zero spend and zero flakiness: it proves
                    the assertions and the gate work, not the model.

  OnlineAdapter   — calls the real single egress utils.llm_client.completion with
                    the case's messages. Used only when explicitly requested AND a
                    provider key is configured; otherwise the runner refuses to go
                    online (so no one accidentally bills a CI run).

A case is a dict from the suite YAML:
  id:        unique string
  feature:   optional tag passed through to completion(_feature=...)
  model:     optional model id (defaults to completion()'s default)
  messages:  [{role, content}, ...]   (online)
  vars:      optional dict for simple {{name}} templating in messages
  stub_output: string returned verbatim by the OfflineAdapter (offline)
  assert:    list of assertion specs (see harness.py)
"""
from __future__ import annotations

import re
import time

from evals.harness import EvalResult


def _render(text: str, variables: dict) -> str:
    def sub(m):
        key = m.group(1).strip()
        return str((variables or {}).get(key, m.group(0)))
    return re.sub(r"\{\{\s*([\w.]+)\s*\}\}", sub, text or "")


def _messages(case: dict) -> list[dict]:
    variables = case.get("vars") or {}
    out = []
    for msg in case.get("messages") or []:
        out.append({"role": msg.get("role", "user"), "content": _render(msg.get("content", ""), variables)})
    return out


class OfflineAdapter:
    """Deterministic. Never touches the network."""
    name = "offline"

    def run(self, case: dict) -> EvalResult:
        t0 = time.time()
        if "stub_output" in case:
            out = _render(str(case["stub_output"]), case.get("vars") or {})
        else:
            # Echo the last user message so no-stub cases are still runnable offline.
            msgs = _messages(case)
            out = msgs[-1]["content"] if msgs else ""
        return EvalResult(output=out, latency_ms=int((time.time() - t0) * 1000),
                          meta={"adapter": self.name})


class OnlineAdapter:
    """Calls the real model via the single egress. Costs tokens."""
    name = "online"

    def run(self, case: dict) -> EvalResult:
        from utils import llm_client
        t0 = time.time()
        kwargs = {}
        if case.get("model"):
            kwargs["model"] = case["model"]
        if case.get("feature"):
            kwargs["_feature"] = case["feature"]
        try:
            resp = llm_client.completion(messages=_messages(case), timeout=case.get("timeout", 60), **kwargs)
            text = resp.choices[0].message.content if resp.choices else ""
            usage = getattr(resp, "usage", None)
            return EvalResult(
                output=text or "",
                latency_ms=int((time.time() - t0) * 1000),
                meta={"adapter": self.name,
                      "provider": getattr(resp, "provider", None),
                      "model": getattr(resp, "used_model", None),
                      "total_tokens": getattr(usage, "total_tokens", 0) if usage else 0},
            )
        except Exception as e:
            return EvalResult(output="", latency_ms=int((time.time() - t0) * 1000),
                              meta={"adapter": self.name}, error=f"{type(e).__name__}: {e}")


def get_adapter(mode: str):
    return OnlineAdapter() if str(mode).lower() == "online" else OfflineAdapter()
