"""
utils/langfuse_client.py
------------------------
The architecture's "Evaluation Layer -> Langfuse (Traces & Scores)" leg, wired as
a FLAG-OFF, no-op-without-keys, reversible integration. It gives the existing AI
gateway an optional observability sink: a Langfuse *generation* per metered LLM
call, and eval pass/fail + suite *scores* per `python -m evals.run_evals` run.

OFF BY DEFAULT. Inert unless ALL of these hold — exactly the Sentry / OTel /
Turnstile pattern, so shipping it changes nothing until the env is set:

    LANGFUSE_ENABLED=1
    LANGFUSE_PUBLIC_KEY=pk-lf-...
    LANGFUSE_SECRET_KEY=sk-lf-...
    LANGFUSE_HOST=https://cloud.langfuse.com        # optional; SDK default used if unset

...and the optional `langfuse` package is installed (`pip install langfuse`). When
the flag is off, either key is missing, or the package is absent, every function
here is a complete NO-OP that NEVER raises. The metering/eval paths behave
byte-identically to a build without this module.

LAZY DEPENDENCY: `langfuse` is a documented memory-pressure risk for this app, so
it is imported LAZILY inside functions — never at module top and never at app
boot. A disabled build never touches it.

PRIVACY (ZDR / DPDP-critical): this is a legal product. Generations and scores
carry OPERATION METADATA ONLY — feature, model, provider, token COUNTS, latency,
outcome. NEVER the prompt text, the completion text, document content, or any
matter data. Same discipline as utils/ai_events.py and utils/otel.py. The payload
builders below deliberately have no field for input/output/prompt/messages.
"""
from __future__ import annotations

import os
import logging

_log = logging.getLogger(__name__)

# Cached client once a successful init happens; the sentinel distinguishes
# "not yet tried" (None) from "tried and unavailable" (_UNAVAILABLE) so a missing
# package / bad config is probed at most once, not on every metered call.
_CLIENT = None
_UNAVAILABLE = object()


def _flag_on() -> bool:
    return (os.getenv("LANGFUSE_ENABLED") or "0").strip().lower() in ("1", "true", "yes", "on")


def _keys_present() -> bool:
    return bool((os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip()
                and (os.getenv("LANGFUSE_SECRET_KEY") or "").strip())


def enabled() -> bool:
    """True only when the flag is on AND both keys are configured.

    This is a cheap, env-only check (no import of `langfuse`); callers use it to
    short-circuit before building any payload. The package may still be absent —
    `_client()` handles that and degrades to a no-op.
    """
    return _flag_on() and _keys_present()


def _client():
    """Lazily build (and cache) the Langfuse client, or return None.

    Imports `langfuse` INSIDE this function so a disabled build never loads it.
    Returns None — never raises — when disabled, keys missing, package absent, or
    construction fails. Cached so the probe happens at most once.
    """
    global _CLIENT
    if not enabled():
        return None
    if _CLIENT is _UNAVAILABLE:
        return None
    if _CLIENT is not None:
        return _CLIENT
    try:
        from langfuse import Langfuse  # lazy: optional dependency, never at boot
        kwargs = {
            "public_key": (os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip(),
            "secret_key": (os.getenv("LANGFUSE_SECRET_KEY") or "").strip(),
        }
        host = (os.getenv("LANGFUSE_HOST") or "").strip()
        if host:
            kwargs["host"] = host
        _CLIENT = Langfuse(**kwargs)
        return _CLIENT
    except Exception as exc:  # noqa: BLE001 — package missing / bad config / init error
        _log.debug("langfuse client unavailable: %s", exc)
        _CLIENT = _UNAVAILABLE
        return None


def _generation_payload(*, feature, model, provider, prompt_tokens, completion_tokens,
                        total_tokens, latency_ms, outcome) -> dict:
    """Build the METADATA-ONLY generation payload sent to Langfuse.

    Deliberately has NO input/output/prompt/messages field — the whole privacy
    contract lives here, and the tests assert the shape stays metadata-only.
    """
    tt = int(total_tokens or 0) or (int(prompt_tokens or 0) + int(completion_tokens or 0))
    return {
        "name": f"llm.{feature}" if feature else "llm",
        "model": str(model) if model else None,
        "usage_details": {
            "input": int(prompt_tokens or 0),
            "output": int(completion_tokens or 0),
            "total": tt,
        },
        "level": "ERROR" if str(outcome or "").lower() == "error" else "DEFAULT",
        "metadata": {
            "feature": feature,
            "provider": provider,
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "total_tokens": tt,
            "latency_ms": int(latency_ms or 0),
            "outcome": outcome,
        },
    }


def record_generation(*, feature, model=None, provider=None, prompt_tokens=0,
                      completion_tokens=0, total_tokens=0, latency_ms=0,
                      outcome="ok") -> None:
    """Best-effort Langfuse generation for one metered LLM call. Never raises.

    METADATA ONLY — token counts, not text. Complete no-op when disabled, keys
    missing, or the `langfuse` package is absent. This is the per-completion trace
    hook; it is called from utils.ai_events.record_ai_event (the single metering
    seam), so every metered call — llm_client.completion() and the raw-SDK
    meter() context manager alike — is covered.
    """
    client = _client()
    if client is None:
        return
    try:
        payload = _generation_payload(
            feature=feature, model=model, provider=provider,
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            total_tokens=total_tokens, latency_ms=latency_ms, outcome=outcome,
        )
        # A generation is a trace with a single observation; the SDK's top-level
        # helper creates both. Guard the call shape across SDK versions.
        fn = getattr(client, "generation", None) or getattr(client, "start_generation", None)
        if fn is None:
            return
        gen = fn(**payload)
        # v3 start_generation returns an object that must be ended; v2 generation
        # self-contains. End if the handle supports it. Best-effort.
        end = getattr(gen, "end", None) if gen is not None else None
        if callable(end):
            try:
                end()
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001
        _log.debug("langfuse record_generation skipped: %s", exc)


def record_score(*, name, value, comment=None, metadata=None) -> None:
    """Best-effort Langfuse score. Never raises. No-op when disabled/unavailable.

    Used by the eval runner to push each case's pass/fail and the suite score.
    Carries only the score name/value and synthetic eval metadata — no model
    input/output text.
    """
    client = _client()
    if client is None:
        return
    try:
        fn = getattr(client, "create_score", None) or getattr(client, "score", None)
        if fn is None:
            return
        kwargs = {"name": str(name), "value": value}
        if comment is not None:
            kwargs["comment"] = str(comment)
        if metadata is not None:
            kwargs["metadata"] = metadata
        try:
            fn(**kwargs)
        except TypeError:
            # Older/newer SDKs may not accept metadata/comment; retry minimal.
            fn(name=str(name), value=value)
    except Exception as exc:  # noqa: BLE001
        _log.debug("langfuse record_score skipped: %s", exc)


def record_eval_report(report: dict) -> None:
    """Push an evals.run_evals report to Langfuse as scores. Best-effort, no-op
    when disabled. One score per case (pass=1/fail=0), one per-suite pass_rate,
    and one overall pass_rate. Metadata only — suite/case ids, never prompts."""
    if _client() is None or not isinstance(report, dict):
        return
    try:
        mode = report.get("mode")
        for suite in report.get("suites") or []:
            suite_name = suite.get("suite")
            for case in suite.get("results") or []:
                record_score(
                    name="eval.case",
                    value=1 if case.get("passed") else 0,
                    comment=case.get("error") or None,
                    metadata={"suite": suite_name, "case": case.get("id"),
                              "feature": case.get("feature"), "mode": mode},
                )
            record_score(
                name="eval.suite.pass_rate",
                value=float(suite.get("pass_rate") or 0.0),
                metadata={"suite": suite_name, "total": suite.get("total"),
                          "passed": suite.get("passed"), "mode": mode},
            )
        record_score(
            name="eval.overall.pass_rate",
            value=float(report.get("pass_rate") or 0.0),
            metadata={"total": report.get("total"), "passed": report.get("passed"),
                      "gate": report.get("gate"), "ok": report.get("ok"), "mode": mode},
        )
        flush()
    except Exception as exc:  # noqa: BLE001
        _log.debug("langfuse record_eval_report skipped: %s", exc)


def flush() -> None:
    """Best-effort flush of any buffered events. Never raises; no-op when off."""
    client = _client()
    if client is None:
        return
    try:
        fn = getattr(client, "flush", None)
        if callable(fn):
            fn()
    except Exception as exc:  # noqa: BLE001
        _log.debug("langfuse flush skipped: %s", exc)
