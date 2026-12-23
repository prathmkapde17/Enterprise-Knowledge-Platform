"""OpenAI-compatible async LLM provider with bounded retry and offline extractive fallback."""
from __future__ import annotations

import asyncio
import json
import random
from typing import Protocol

from app.core.config import Settings
from app.core.errors import BadGatewayError, ServiceUnavailableError
from app.llm.prompts import build_answer_messages
from app.retrieval.contracts import RetrievedChunk


class LLMProvider(Protocol):
    async def generate_answer(
        self,
        *,
        question: str,
        chunks: list[RetrievedChunk],
        repair_note: str | None = None,
    ) -> str: ...


class OfflineExtractiveLLMProvider:
    """Deterministic grounded responder when no LLM API key is configured."""

    async def generate_answer(
        self,
        *,
        question: str,
        chunks: list[RetrievedChunk],
        repair_note: str | None = None,
    ) -> str:
        if not chunks:
            return json.dumps({"answer": "", "cited_chunk_ids": [], "abstained": True})
        top = chunks[:2]
        snippets = " ".join(c.content.strip() for c in top)
        return json.dumps(
            {
                "answer": f"Based on the authorized documents: {snippets}",
                "cited_chunk_ids": [str(c.chunk_id) for c in top],
                "abstained": False,
            }
        )


class OpenAICompatibleLLMProvider:
    def __init__(self, settings: Settings) -> None:
        from openai import AsyncOpenAI

        self._settings = settings
        base_url = (settings.llm_base_url or "").strip() or None
        self._client = AsyncOpenAI(
            api_key=settings.llm_api_key,
            base_url=base_url,
            timeout=settings.llm_timeout_seconds,
        )

    async def generate_answer(
        self,
        *,
        question: str,
        chunks: list[RetrievedChunk],
        repair_note: str | None = None,
    ) -> str:
        from openai import APIConnectionError, APIStatusError, APITimeoutError
        from openai.types.shared_params import ResponseFormatJSONObject

        messages = build_answer_messages(
            question=question,
            chunks=chunks,
            repair_note=repair_note,
        )
        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                resp = await self._client.chat.completions.create(
                    model=self._settings.llm_model,
                    messages=messages,  # type: ignore[arg-type]
                    temperature=0.1,
                    max_tokens=self._settings.llm_max_output_tokens,
                    response_format=ResponseFormatJSONObject(type="json_object"),
                )
                return str(resp.choices[0].message.content or "")
            except APITimeoutError as exc:
                if attempt >= max_retries:
                    raise ServiceUnavailableError(
                        "Upstream LLM request timed out. Please try again.",
                        code="LLM_TIMEOUT",
                    ) from exc
            except APIConnectionError as exc:
                if attempt >= max_retries:
                    raise ServiceUnavailableError(
                        "Unable to reach the configured LLM provider.",
                        code="LLM_UNREACHABLE",
                    ) from exc
            except APIStatusError as exc:
                transient = exc.status_code in {429, 500, 502, 503, 504}
                if not transient:
                    raise BadGatewayError(
                        f"Upstream LLM provider rejected the request (HTTP {exc.status_code}). "
                        "Verify LLM_MODEL and LLM_API_KEY configuration.",
                        code="UPSTREAM_LLM_ERROR",
                    ) from exc
                if attempt >= max_retries:
                    raise ServiceUnavailableError(
                        f"Upstream LLM provider is temporarily unavailable (HTTP {exc.status_code}).",
                        code="LLM_UNAVAILABLE",
                    ) from exc
            delay = (0.5 * (2**attempt)) + random.uniform(0.0, 0.25)
            await asyncio.sleep(delay)
        return ""


def build_llm_provider(settings: Settings) -> LLMProvider:
    if not settings.llm_api_key.strip():
        return OfflineExtractiveLLMProvider()
    return OpenAICompatibleLLMProvider(settings)
