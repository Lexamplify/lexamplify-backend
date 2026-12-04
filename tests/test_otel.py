"""OpenTelemetry tracing hooks — flag-gated, fail-open.
Standalone (no app import) so it's fast and deterministic."""
import importlib

import pytest


def _fresh(monkeypatch, enabled):
    """Reload utils.otel with the flag set, returning the fresh module."""
    if enabled:
        monkeypatch.setenv("AI_OTEL_ENABLED", "1")
    else:
        monkeypatch.delenv("AI_OTEL_ENABLED", raising=False)
    import utils.otel as otel
    importlib.reload(otel)
    return otel


def test_disabled_is_a_noop(monkeypatch):
    otel = _fresh(monkeypatch, enabled=False)
    assert otel.init_tracing(None) is False
    # span() yields (None) and runs the body exactly once, without error.
    ran = 0
    with otel.span("x", foo="bar") as sp:
        ran += 1
        assert sp is None
    assert ran == 1
    otel.set_attributes(foo="bar")   # never raises when disabled


def test_disabled_span_propagates_body_exception(monkeypatch):
    otel = _fresh(monkeypatch, enabled=False)
    with pytest.raises(ValueError):
        with otel.span("x"):
            raise ValueError("boom")


def test_enabled_span_records_and_propagates(monkeypatch):
    pytest.importorskip("opentelemetry.sdk.trace")
    otel = _fresh(monkeypatch, enabled=True)
    assert otel.init_tracing(None) is True
    # Happy path: body runs once, span yielded is not None.
    seen = []
    with otel.span("ai.completion", **{"ai.model.primary": "groq/x"}) as sp:
        seen.append(sp)
        otel.set_attributes(**{"ai.total_tokens": 42})
    assert len(seen) == 1 and seen[0] is not None
    # Error path: the body's exception still propagates (span records it, no double-yield).
    with pytest.raises(RuntimeError):
        with otel.span("ai.completion"):
            raise RuntimeError("kaboom")


def test_enabled_without_endpoint_still_boots(monkeypatch):
    pytest.importorskip("opentelemetry.sdk.trace")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    otel = _fresh(monkeypatch, enabled=True)
    # No exporter configured -> still initialises (spans just aren't shipped).
    assert otel.init_tracing(None) is True
