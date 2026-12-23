"""Structured safe logging with secret and content redaction."""
from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

_REQUEST_ID_CTX: ContextVar[str] = ContextVar("ekp_request_id", default="")

_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}")
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]+")
_DSN_CRED_RE = re.compile(r"(postgresql(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)")
_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "jwt_secret_key",
        "secret",
        "api_key",
        "llm_api_key",
        "authorization",
        "access_token",
        "token",
        "s3_secret_key",
        "langfuse_secret_key",
        "raw_prompt",
        "raw_answer",
        "document_content",
    }
)


def set_request_id(request_id: str) -> None:
    _REQUEST_ID_CTX.set(request_id)


def get_request_id() -> str:
    return _REQUEST_ID_CTX.get()


def redact_text(value: str) -> str:
    value = _BEARER_RE.sub("Bearer [REDACTED]", value)
    value = _JWT_RE.sub("[REDACTED_JWT]", value)
    value = _DSN_CRED_RE.sub(r"\1[REDACTED]\3", value)
    return value


def redact_mapping(data: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for key, val in data.items():
        if key.lower() in _SENSITIVE_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(val, dict):
            sanitized[key] = redact_mapping(val)
        elif isinstance(val, str):
            sanitized[key] = redact_text(val)
        else:
            sanitized[key] = val
    return sanitized


class SafeJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        req_id = _REQUEST_ID_CTX.get()
        if req_id:
            payload["request_id"] = req_id
        extra_fields = getattr(record, "safe_fields", None)
        if isinstance(extra_fields, dict):
            payload["fields"] = redact_mapping(extra_fields)
        if record.exc_info and record.exc_info[0] is not None:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger("app")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(SafeJsonFormatter())
        root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(name)
