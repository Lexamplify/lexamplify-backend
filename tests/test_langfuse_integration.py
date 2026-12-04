"""Langfuse integration — flag-off, no-op-without-keys, metadata-only.

Proves the three safety contracts of utils/langfuse_client and its hooks:
  1. disabled (flag off) -> complete no-op, never raises
  2. enabled-but-no-keys / package-absent -> still a safe no-op, never raises
  3. when it DOES emit, the payload is METADATA ONLY — no prompt/response text
     ever reaches the Langfuse client (ZDR/DPDP contract).

Standalone and deterministic: no real `langfuse` package, no network, no app
import. We drive the module directly and (for the emit path) inject a fake client
so we can inspect exactly what would be sent.
"""
import importlib

import pytest


def _fresh(monkeypatch, *, enabled, keys=True):
    """Reload utils.langfuse_client with the env set, returning the fresh module."""
    if enabled:
        monkeypatch.setenv("LANGFUSE_ENABLED", "1")
    else:
        monkeypatch.delenv("LANGFUSE_ENABLED", raising=False)
    if keys:
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
        monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    else:
        monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
        monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    import utils.langfuse_client as lf
    importlib.reload(lf)
    return lf


# Keys that would carry prompt/response/document TEXT. Langfuse's own usage block
# legitimately uses input/output/total for TOKEN COUNTS (ints), so the contract we
# enforce is: none of these keys may ever carry a string value (= actual text).
_TEXT_KEYS = {"input", "output", "prompt", "prompt_text", "completion",
              "completion_text", "messages", "content", "text", "response",
              "input_text", "output_text"}

# Short identifier strings that are expected metadata (not prompt/response text).
_ALLOWED_STRING_KEYS = {"name", "model", "provider", "feature", "outcome", "level",
                        "comment", "suite", "case", "mode"}


def _assert_metadata_only(payload: dict):
    """Fail if the payload could carry prompt/response/document text.

    Two structural guarantees:
      - no text-carrying key (input/output/prompt/...) ever holds a string
      - every string value lives under a known short-identifier metadata key
    Token counts (ints under usage input/output/total) are fine.
    """
    assert isinstance(payload, dict)

    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, str):
                    assert k not in _TEXT_KEYS, f"text under forbidden key {k!r}: {v!r}"
                    assert k in _ALLOWED_STRING_KEYS, f"unexpected string payload key {k!r}: {v!r}"
                walk(v)
        elif isinstance(obj, (list, tuple)):
            for v in obj:
                walk(v)

    walk(payload)


class _FakeClient:
    """Records calls instead of talking to Langfuse."""
    def __init__(self):
        self.generations = []
        self.scores = []
        self.flushes = 0

    def generation(self, **kwargs):
        self.generations.append(kwargs)
        return None

    def create_score(self, **kwargs):
        self.scores.append(kwargs)
        return None

    def flush(self):
        self.flushes += 1


# ── 1. disabled = no-op ───────────────────────────────────────────────────────
def test_disabled_is_a_noop(monkeypatch):
    lf = _fresh(monkeypatch, enabled=False, keys=True)
    assert lf.enabled() is False
    assert lf._client() is None
    # None of these raise or do anything observable.
    lf.record_generation(feature="chat", model="m", provider="groq",
                         prompt_tokens=7, completion_tokens=3, total_tokens=10,
                         latency_ms=5, outcome="ok")
    lf.record_score(name="eval.case", value=1)
    lf.record_eval_report({"mode": "offline", "suites": [], "pass_rate": 1.0})
    lf.flush()


# ── 2. enabled but no keys / package absent = safe no-op ───────────────────────
def test_enabled_without_keys_is_a_noop(monkeypatch):
    lf = _fresh(monkeypatch, enabled=True, keys=False)
    # Flag on but keys missing -> not enabled, client None, functions inert.
    assert lf.enabled() is False
    assert lf._client() is None
    lf.record_generation(feature="chat", model="m", provider="groq",
                         prompt_tokens=1, completion_tokens=1, total_tokens=2,
                         latency_ms=1, outcome="ok")  # must not raise


def test_enabled_with_keys_but_package_absent_is_a_noop(monkeypatch):
    lf = _fresh(monkeypatch, enabled=True, keys=True)
    # Flag + keys present, but the optional `langfuse` package is NOT installed
    # in this env, so _client() degrades to None and everything stays a no-op.
    assert lf.enabled() is True
    assert lf._client() is None            # import of `langfuse` fails -> None
    lf.record_generation(feature="chat", model="m", provider="groq",
                         prompt_tokens=5, completion_tokens=5, total_tokens=10,
                         latency_ms=9, outcome="ok")   # never raises
    lf.record_score(name="eval.case", value=0)         # never raises


# ── 3. when it DOES emit, payload is metadata-only ─────────────────────────────
def test_generation_payload_is_metadata_only():
    import utils.langfuse_client as lf
    payload = lf._generation_payload(
        feature="contract_analysis", model="gpt-4o-mini", provider="openai",
        prompt_tokens=120, completion_tokens=40, total_tokens=160,
        latency_ms=842, outcome="ok",
    )
    _assert_metadata_only(payload)
    # The metadata is exactly the agreed fields — counts, not text.
    md = payload["metadata"]
    assert md["feature"] == "contract_analysis"
    assert md["provider"] == "openai"
    assert md["prompt_tokens"] == 120
    assert md["completion_tokens"] == 40
    assert md["total_tokens"] == 160
    assert md["latency_ms"] == 842
    assert md["outcome"] == "ok"
    assert payload["model"] == "gpt-4o-mini"


def test_record_generation_sends_metadata_only_to_client(monkeypatch):
    lf = _fresh(monkeypatch, enabled=True, keys=True)
    fake = _FakeClient()
    monkeypatch.setattr(lf, "_client", lambda: fake)
    lf.record_generation(feature="chat", model="groq/x", provider="groq",
                         prompt_tokens=11, completion_tokens=22, total_tokens=33,
                         latency_ms=100, outcome="ok")
    assert len(fake.generations) == 1
    _assert_metadata_only(fake.generations[0])
    # No positional text slipped through either — only known metadata kwargs.
    assert "input" not in fake.generations[0]
    assert "output" not in fake.generations[0]


def test_error_outcome_sets_error_level(monkeypatch):
    lf = _fresh(monkeypatch, enabled=True, keys=True)
    fake = _FakeClient()
    monkeypatch.setattr(lf, "_client", lambda: fake)
    lf.record_generation(feature="chat", model="m", provider="groq",
                         outcome="error", latency_ms=12)
    assert fake.generations[0]["level"] == "ERROR"


def test_record_eval_report_pushes_case_and_suite_scores(monkeypatch):
    lf = _fresh(monkeypatch, enabled=True, keys=True)
    fake = _FakeClient()
    monkeypatch.setattr(lf, "_client", lambda: fake)
    report = {
        "mode": "offline", "total": 2, "passed": 1, "pass_rate": 0.5,
        "gate": 0.8, "ok": False,
        "suites": [{
            "suite": "legal_smoke", "total": 2, "passed": 1, "pass_rate": 0.5,
            "results": [
                {"id": "a", "feature": "chat", "passed": True, "error": None},
                {"id": "b", "feature": "chat", "passed": False, "error": "mismatch"},
            ],
        }],
    }
    lf.record_eval_report(report)
    names = [s["name"] for s in fake.scores]
    assert names.count("eval.case") == 2
    assert "eval.suite.pass_rate" in names
    assert "eval.overall.pass_rate" in names
    # case values are pass=1 / fail=0
    case_vals = sorted(s["value"] for s in fake.scores if s["name"] == "eval.case")
    assert case_vals == [0, 1]
    # every score payload is metadata-only (ids/mode, no prompt/response text)
    for s in fake.scores:
        _assert_metadata_only(s)
    assert fake.flushes == 1


# ── the ai_events seam stays byte-identical when Langfuse is disabled ──────────
def test_ai_events_hook_is_inert_when_disabled(monkeypatch):
    """record_ai_event must still work (and not touch Langfuse) when the flag is
    off. We disable the DB write path too so the test needs no app/DB."""
    monkeypatch.delenv("LANGFUSE_ENABLED", raising=False)
    from utils import ai_events
    import utils.langfuse_client as lf
    importlib.reload(lf)

    called = {"n": 0}
    monkeypatch.setattr(lf, "record_generation", lambda **kw: called.__setitem__("n", called["n"] + 1))
    # Neutralise the DB leg so this is a pure unit test of the hook.
    monkeypatch.setattr(ai_events, "_access", type("X", (), {"_conn": staticmethod(lambda: (_ for _ in ()).throw(RuntimeError("no db")))}))
    monkeypatch.setenv("AI_EVENTS_ENABLED", "1")

    # Must not raise even though the DB conn errors; the Langfuse hook runs but is
    # a no-op (disabled) — our stub counts the call, and it stays safe either way.
    ai_events.record_ai_event(feature="chat", provider="groq", model="m",
                              prompt_tokens=1, completion_tokens=1, total_tokens=2,
                              latency_ms=3, outcome="ok")
    # The hook was invoked exactly once (its internal disabled-check is the no-op,
    # not the absence of the call).
    assert called["n"] == 1
