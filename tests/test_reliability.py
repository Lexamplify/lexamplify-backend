"""Circuit breaker + dead-letter store — the AI-gateway reliability layer.
Standalone (no app import), so fast and deterministic."""
from utils import circuit_breaker as cb
from utils import dead_letter as dl
from utils import scale_cache


def test_breaker_disabled_is_a_noop(monkeypatch):
    monkeypatch.delenv("AI_CIRCUIT_BREAKER_ENABLED", raising=False)
    cb.reset()
    for _ in range(10):
        cb.record_failure("ai:x")
    assert cb.allow("ai:x") is True          # never trips when disabled
    assert cb.state("ai:x") == "closed"


def test_breaker_opens_trials_and_recovers(monkeypatch):
    monkeypatch.setenv("AI_CIRCUIT_BREAKER_ENABLED", "1")
    monkeypatch.setenv("AI_CB_FAIL_THRESHOLD", "3")
    monkeypatch.setenv("AI_CB_RECOVERY_SECONDS", "30")
    cb.reset()
    clock = {"t": 1000.0}
    monkeypatch.setattr(cb.time, "time", lambda: clock["t"])

    cb.record_failure("ai:g"); cb.record_failure("ai:g")
    assert cb.allow("ai:g") is True          # below threshold -> closed
    cb.record_failure("ai:g")
    assert cb.allow("ai:g") is False         # threshold hit -> open
    assert cb.state("ai:g") == "open"

    clock["t"] += 10
    assert cb.allow("ai:g") is False         # still cooling down
    clock["t"] += 25
    assert cb.allow("ai:g") is True          # cooldown elapsed -> half-open trial
    assert cb.state("ai:g") == "half_open"

    cb.record_failure("ai:g")                # trial fails -> re-open
    assert cb.allow("ai:g") is False
    clock["t"] += 40
    assert cb.allow("ai:g") is True          # cooldown again -> trial
    cb.record_success("ai:g")                # trial succeeds -> closed
    assert cb.state("ai:g") == "closed"
    assert cb.allow("ai:g") is True


def test_dead_letter_records_metadata_only(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_DLQ_ENABLED", "1")
    monkeypatch.setenv("SCALE_CACHE_DISABLED", "1")     # force the file backend
    monkeypatch.setattr(scale_cache, "_CLIENT", None, raising=False)
    monkeypatch.setattr(dl, "_FILE", str(tmp_path / "dlq.json"))

    dl.record("tasks.contract_tasks.analyze_contract_task", "task-abc", ValueError("model timed out"))
    rows = dl.recent(10)
    assert rows, "expected a dead-letter entry"
    top = rows[0]
    assert top["task_id"] == "task-abc"
    assert top["error_type"] == "ValueError"
    assert "model timed out" in top["error"]
    # Privacy: never stores task args/kwargs (they carry contract text).
    assert "args" not in top and "kwargs" not in top


def test_dead_letter_disabled_is_a_noop(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_DLQ_ENABLED", "0")
    monkeypatch.setattr(dl, "_FILE", str(tmp_path / "dlq2.json"))
    dl.record("t", "id", RuntimeError("x"))
    assert dl.recent(10) == []
