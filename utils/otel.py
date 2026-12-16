"""
utils/otel.py
-------------
OpenTelemetry tracing for LexAmplify — flag-gated, additive, and fail-open.

Why: the AI-gateway + async work (contract analysis, RAG, streaming drafts)
spans multiple processes (web <-> Celery) and several provider hops. Distributed
traces make a slow or failing request legible end-to-end. This is the hook layer:
it wires a TracerProvider + an OTLP exporter and exposes a tiny `span()` helper the
hot paths can use without importing the Flask app.

OFF BY DEFAULT. Inert unless AI_OTEL_ENABLED=1 — exactly like the Sentry/Turnstile
pattern, so shipping it changes nothing until the env is set. When off, `span()` is
a no-op context manager and init_tracing() returns False.

TO ENABLE (on the box /etc/lexamplify/backend.env, then restart):

    AI_OTEL_ENABLED=1
    OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318   # collector (OTLP/HTTP)
    OTEL_SERVICE_NAME=lexamplify-backend                # optional
    # OTEL_CONSOLE=1                                     # optional: also print spans

PII SAFETY: this is a legal product. Spans carry OPERATION METADATA ONLY — names,
model ids, provider, token counts, latency, outcome. Never attach prompt/response
text, contract content, or user identifiers as span attributes. Same discipline as
utils/ai_events.py and the Sentry before_send scrubber.

ROBUSTNESS: opentelemetry-api + -sdk are expected; the Flask/requests
auto-instrumentation packages are OPTIONAL and skipped cleanly when absent. Any
import or init error leaves tracing off and never breaks app boot. `span()` catches
everything and always yields, so an instrumented hot path cannot be taken down by a
telemetry fault.
"""
from __future__ import annotations

import os
import logging
from contextlib import contextmanager

_log = logging.getLogger(__name__)

# Resolved tracer once init succeeds; stays None when disabled/unavailable so
# span() short-circuits to a cheap no-op.
_TRACER = None
_INITED = False


def _enabled() -> bool:
    return os.getenv("AI_OTEL_ENABLED", "0") == "1"


def init_tracing(app=None) -> bool:
    """Initialise OpenTelemetry tracing if AI_OTEL_ENABLED=1. Returns True if enabled.

    Safe to call once at app boot. Never raises — on any problem it logs and
    leaves tracing off. Optional Flask/requests auto-instrumentation is applied
    only when those packages are installed.
    """
    global _TRACER, _INITED
    _INITED = True
    if not _enabled():
        _log.info("otel: disabled (AI_OTEL_ENABLED != 1)")
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except Exception as e:  # api/sdk missing -> stay off, boot unaffected
        _log.warning("otel: AI_OTEL_ENABLED=1 but opentelemetry sdk missing (%s); tracing off", e)
        return False

    try:
        service = (os.getenv("OTEL_SERVICE_NAME") or "lexamplify-backend").strip()
        environment = (os.getenv("SENTRY_ENVIRONMENT") or os.getenv("FLASK_ENV") or "production").strip()
        resource = Resource.create({"service.name": service, "deployment.environment": environment})
        provider = TracerProvider(resource=resource)

        exported = False
        endpoint = (os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or "").strip()
        if endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
                exported = True
            except Exception as e:
                _log.warning("otel: OTLP exporter unavailable (%s); set the exporter package to ship spans", e)
        if os.getenv("OTEL_CONSOLE", "0") == "1":
            try:
                from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
                provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
                exported = True
            except Exception:
                pass

        trace.set_tracer_provider(provider)
        _TRACER = trace.get_tracer("lexamplify")

        # Optional auto-instrumentation — present only if the extra packages are
        # installed. Absence is normal and must not warn loudly or fail.
        if app is not None:
            try:
                from opentelemetry.instrumentation.flask import FlaskInstrumentor
                FlaskInstrumentor().instrument_app(app)
            except Exception:
                pass
        try:
            from opentelemetry.instrumentation.requests import RequestsInstrumentor
            RequestsInstrumentor().instrument()
        except Exception:
            pass

        if app is not None:
            try:
                app.extensions["otel_tracer"] = _TRACER
            except Exception:
                pass
        _log.info("otel: enabled (service=%s env=%s exporter=%s)", service, environment,
                  "on" if exported else "none")
        return True
    except Exception as e:  # never let telemetry setup take down app boot
        _log.warning("otel: init failed (%s); tracing off", e)
        _TRACER = None
        return False


@contextmanager
def span(name: str, **attributes):
    """Context manager for a trace span. No-op (and never raises) when tracing is
    disabled or unavailable. Records an exception + error status if the body raises,
    then re-raises so behaviour is unchanged.

    ATTRIBUTES ARE METADATA ONLY — model id, provider, token counts, latency,
    outcome. Never pass prompt/response text or user identifiers.
    """
    tracer = _TRACER
    if tracer is None:
        # Lazy first-call init so a hot path that forgot to call init_tracing()
        # still behaves (and still no-ops when the flag is off).
        if not _INITED:
            try:
                init_tracing(None)
            except Exception:
                pass
            tracer = _TRACER
    if tracer is None:
        yield None
        return

    # Enter the span manually so a fault in the tracer FALLS BACK to running the
    # body untraced, while a genuine exception from the body PROPAGATES unchanged.
    # (A single-yield generator can't do both inside one try/except — that would
    # yield twice when the body raises.)
    try:
        cm = tracer.start_as_current_span(name)
        sp = cm.__enter__()
    except Exception:
        yield None            # tracer setup failed -> run body untraced
        return

    try:
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(k, v)
    except Exception:
        pass

    try:
        yield sp
    except Exception as e:
        try:
            sp.record_exception(e)
            from opentelemetry.trace import Status, StatusCode
            sp.set_status(Status(StatusCode.ERROR))
        except Exception:
            pass
        try:
            cm.__exit__(type(e), e, e.__traceback__)
        except Exception:
            pass
        raise                 # body's exception must reach the caller
    else:
        try:
            cm.__exit__(None, None, None)
        except Exception:
            pass


def set_attributes(**attributes) -> None:
    """Best-effort attach metadata to the current span, if any. Never raises."""
    if _TRACER is None:
        return
    try:
        from opentelemetry import trace
        sp = trace.get_current_span()
        if sp is None:
            return
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(k, v)
    except Exception:
        pass
