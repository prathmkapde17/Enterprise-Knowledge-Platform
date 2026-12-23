"""Safe OpenTelemetry tracing spans (raw content disabled by default)."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import format_trace_id

from app.core.config import Settings

TRACER_NAME = "enterprise_knowledge_platform"


def setup_telemetry(settings: Settings) -> None:
    if not settings.otel_exporter_otlp_endpoint:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.otel_service_name})
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint))
    )
    trace.set_tracer_provider(provider)


@contextmanager
def start_span(name: str, **safe_attributes: Any):
    tracer = trace.get_tracer(TRACER_NAME)
    clean = {k: v for k, v in safe_attributes.items() if v is not None}
    with tracer.start_as_current_span(name, attributes=clean) as span:
        yield span


def current_trace_id(fallback: str = "") -> str:
    ctx = trace.get_current_span().get_span_context()
    if ctx and ctx.trace_id:
        return format_trace_id(ctx.trace_id)
    return fallback
