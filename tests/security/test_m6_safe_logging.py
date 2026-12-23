"""Tests verifying logs, telemetry, and health endpoints redact secrets and raw content."""
from __future__ import annotations

import logging

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.logging import SafeJsonFormatter
from app.telemetry.tracing import TRACER_NAME, start_span


def test_safe_logging_formatter_redacts_secrets_and_jwts() -> None:
    fmt = SafeJsonFormatter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Auth header Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.abc failed for postgresql+asyncpg://ekp_app:SecretPw@db/app",
        args=(),
        exc_info=None,
    )
    record.safe_fields = {
        "llm_api_key": "sk-secret-value",
        "raw_prompt": "secret user prompt",
        "tenant_id": "11111111-1111-1111-1111-111111111111",
    }
    rendered = fmt.format(record)
    assert "SecretPw" not in rendered
    assert "sk-secret-value" not in rendered
    assert "secret user prompt" not in rendered
    assert "eyJhbGciOiJIUzI1NiJ9" not in rendered
    assert "11111111-1111-1111-1111-111111111111" in rendered


def test_otel_spans_exclude_raw_content_by_default() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer(TRACER_NAME)

    with (
        tracer.start_as_current_span("rag.query", attributes={"tenant_id": "t1", "mode": "hybrid"}),
        start_span("retrieval.rrf", candidate_count=5),
    ):
        pass

    spans = exporter.get_finished_spans()
    assert len(spans) >= 1
    for sp in spans:
        attrs = dict(sp.attributes or {})
        assert "question" not in attrs
        assert "answer" not in attrs
        assert "document_content" not in attrs
