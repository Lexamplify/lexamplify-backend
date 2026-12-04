"""The eval harness itself — scoring, the offline runner, and the quality gate.
Deterministic and offline: no network, no API key, CI-safe."""
import os
import glob

from evals.harness import EvalResult, check_all
from evals.adapters import OfflineAdapter, get_adapter
from evals import run_evals


def _res(output="", latency_ms=0, error=None):
    return EvalResult(output=output, latency_ms=latency_ms, error=error)


def test_contains_and_not_contains():
    ok, _ = check_all([{"type": "contains", "value": "Section 138"}], _res("... Section 138 ..."))
    assert ok
    ok, _ = check_all([{"type": "not_contains", "value": "As an AI"}], _res("clean answer"))
    assert ok
    ok, _ = check_all([{"type": "not_contains", "value": "As an AI"}], _res("As an AI model..."))
    assert not ok


def test_json_assertions():
    ok, _ = check_all([{"type": "json_valid"}, {"type": "json_has_keys", "keys": ["conflict", "reason"]}],
                      _res('{"conflict": false, "reason": "none"}'))
    assert ok
    ok, _ = check_all([{"type": "json_has_keys", "keys": ["conflict"]}], _res('{"reason": "x"}'))
    assert not ok
    ok, _ = check_all([{"type": "json_valid"}], _res("not json"))
    assert not ok


def test_regex_and_latency_and_length():
    ok, _ = check_all([{"type": "regex", "pattern": r'"date":\s*"\d{4}-\d{2}-\d{2}"'}],
                      _res('{"date": "2026-03-12"}'))
    assert ok
    ok, _ = check_all([{"type": "max_latency_ms", "value": 100}], _res("x", latency_ms=250))
    assert not ok
    ok, _ = check_all([{"type": "max_length", "value": 5}], _res("way too long"))
    assert not ok


def test_adapter_error_fails_case_without_running_assertions():
    ok, details = check_all([{"type": "contains", "value": "x"}], _res(error="boom"))
    assert not ok
    assert details[0]["type"] == "adapter"


def test_unknown_assertion_fails_safely():
    ok, details = check_all([{"type": "does_not_exist"}], _res("whatever"))
    assert not ok and "unknown assertion" in details[0]["reason"]


def test_offline_adapter_is_deterministic_and_stub_wins():
    a = OfflineAdapter()
    case = {"id": "x", "stub_output": "hello {{name}}", "vars": {"name": "world"}}
    r1 = a.run(case)
    r2 = a.run(case)
    assert r1.output == r2.output == "hello world"
    # No stub -> echoes the last user message.
    echo = a.run({"id": "y", "messages": [{"role": "user", "content": "ping"}]})
    assert echo.output == "ping"


def test_get_adapter_defaults_to_offline():
    assert get_adapter("offline").name == "offline"
    assert get_adapter("anything-else").name == "offline"
    assert get_adapter("online").name == "online"


def test_shipped_suites_pass_offline_and_gate_holds(tmp_path):
    # Every shipped golden suite must pass its own gate when run offline (the
    # stub_output encodes the golden expectation). This is the regression guard:
    # if someone tightens an assertion past its stub, CI catches it here.
    suites = sorted(glob.glob(os.path.join(os.path.dirname(run_evals.__file__), "suites", "*.yaml")))
    assert suites, "expected at least one shipped eval suite"
    rc = run_evals.main([*suites])          # offline, default gate
    assert rc == 0, "a shipped eval suite fell below its quality gate offline"


def test_gate_fails_when_a_case_regresses(tmp_path):
    # A suite whose stub cannot satisfy its assertion must trip the gate (exit 1).
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "name: bad\nmin_pass_rate: 1.0\ncases:\n"
        "  - id: broken\n    stub_output: 'nope'\n"
        "    assert:\n      - type: contains\n        value: 'REQUIRED-TOKEN'\n",
        encoding="utf-8",
    )
    rc = run_evals.main([str(bad)])
    assert rc == 1


def test_online_refused_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    rc = run_evals.main(["--online"])
    assert rc == 2       # refused, never bills
