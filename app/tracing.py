"""OpenTelemetry SDK bootstrap + traceparent helpers."""
from __future__ import annotations

import os

from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_provider = None


def init_tracing(service_name: str | None = None):
    global _provider
    if _provider is not None:
        return _provider
    name = service_name or os.getenv("OTEL_SERVICE_NAME", "crypto-ledger")
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://crypto-ledger-tempo:4318/v1/traces")
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    _provider = provider
    return provider


def tracer(name: str | None = None):
    init_tracing()
    return trace.get_tracer(name or os.getenv("OTEL_SERVICE_NAME", "crypto-ledger"))


def current_traceparent() -> str | None:
    ctx = trace.get_current_span().get_span_context() if trace.get_current_span() else None
    if ctx is None or not ctx.is_valid:
        return None
    carrier: dict = {}
    propagate.inject(carrier)
    return carrier.get("traceparent")


def extract_context(traceparent: str | None):
    if not traceparent:
        return None
    carrier = {"traceparent": traceparent}
    return propagate.extract(carrier)
