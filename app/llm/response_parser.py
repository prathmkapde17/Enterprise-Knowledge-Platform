"""Structured LLM response parsing."""
from __future__ import annotations

import json
import re
from uuid import UUID

from pydantic import BaseModel, Field

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


class RawModelAnswer(BaseModel):
    answer: str = Field(default="")
    cited_chunk_ids: list[str] = Field(default_factory=list)
    abstained: bool = False


def parse_structured_answer(raw_text: str) -> RawModelAnswer:
    cleaned = raw_text.strip()
    m = _FENCE_RE.match(cleaned)
    if m:
        cleaned = m.group(1).strip()

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return RawModelAnswer(
                answer=str(data.get("answer", "")),
                cited_chunk_ids=[str(x) for x in (data.get("cited_chunk_ids") or [])],
                abstained=bool(data.get("abstained", False)),
            )
    except (json.JSONDecodeError, TypeError, ValueError):
        pass

    # Fallback: treat raw text as answer with inline [uuid] detection if present
    found_uuids: list[str] = []
    for token in re.findall(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", raw_text):
        try:
            found_uuids.append(str(UUID(token)))
        except ValueError:
            continue
    return RawModelAnswer(answer=raw_text.strip(), cited_chunk_ids=found_uuids, abstained=False)
