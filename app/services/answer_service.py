"""Grounded answer synthesis, abstention gating, and server-side citation validation."""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings
from app.llm.citation_validator import validate_citations
from app.llm.provider import LLMProvider, build_llm_provider
from app.llm.response_parser import parse_structured_answer
from app.retrieval.contracts import RetrievalResult
from app.schemas.query import AbstentionReason, QueryCitation
from app.telemetry.metrics import metrics
from app.telemetry.tracing import start_span

ABSTENTION_MESSAGE = "I could not find sufficient evidence in the documents you are authorized to access."


@dataclass(frozen=True)
class GroundedAnswerResult:
    answer: str
    citations: list[QueryCitation]
    abstained: bool
    abstention_reason: AbstentionReason | None = None


class AnswerService:
    def __init__(
        self,
        *,
        settings: Settings,
        provider: LLMProvider | None = None,
    ) -> None:
        self._settings = settings
        self._provider = provider or build_llm_provider(settings)

    def check_abstention(self, retrieval: RetrievalResult) -> AbstentionReason | None:
        if not retrieval.chunks:
            return "NO_AUTHORIZED_EVIDENCE"

        # Lexical-only queries rely on ts_rank_cd matches rather than embedding cosine similarity.
        if retrieval.mode in {"dense", "hybrid"} and retrieval.max_dense_score is not None:
            # Skip similarity refusal when lexical channel also found direct term matches
            has_lexical_hit = any("lexical" in c.channel_ranks for c in retrieval.chunks)
            if (
                retrieval.max_dense_score < self._settings.abstention_threshold
                and not has_lexical_hit
            ):
                return "LOW_RETRIEVAL_CONFIDENCE"

        if retrieval.mode == "lexical" and retrieval.chunks[0].score <= 0.0:
            return "LOW_RETRIEVAL_CONFIDENCE"

        return None

    async def generate_grounded_answer(
        self,
        *,
        question: str,
        retrieval: RetrievalResult,
    ) -> GroundedAnswerResult:
        with start_span("answer.abstention_check", mode=retrieval.mode) as span:
            reason = self.check_abstention(retrieval)
            if reason is not None:
                span.set_attribute("abstention.reason", reason)
                metrics.inc("abstentions_total", reason=reason)
                return GroundedAnswerResult(
                    answer=ABSTENTION_MESSAGE,
                    citations=[],
                    abstained=True,
                    abstention_reason=reason,
                )

        repair_note: str | None = None
        for attempt in range(2):
            with start_span("answer.generate", attempt=attempt + 1):
                raw_output = await self._provider.generate_answer(
                    question=question,
                    chunks=retrieval.chunks,
                    repair_note=repair_note,
                )

            with start_span("answer.validate_schema"):
                parsed = parse_structured_answer(raw_output)

            if parsed.abstained:
                metrics.inc("abstentions_total", reason="ANSWERABILITY_FAILED")
                return GroundedAnswerResult(
                    answer=ABSTENTION_MESSAGE,
                    citations=[],
                    abstained=True,
                    abstention_reason="ANSWERABILITY_FAILED",
                )

            with start_span("answer.validate_citations"):
                validation = validate_citations(
                    cited_chunk_ids=parsed.cited_chunk_ids,
                    authorized_chunks=retrieval.chunks,
                )

            if not validation.has_invalid and validation.valid_citations:
                return GroundedAnswerResult(
                    answer=parsed.answer.strip() or ABSTENTION_MESSAGE,
                    citations=validation.valid_citations,
                    abstained=False,
                    abstention_reason=None,
                )

            metrics.inc("citation_validation_failures_total")
            if attempt == 0:
                allowed = ", ".join(str(c.chunk_id) for c in retrieval.chunks)
                repair_note = (
                    "Previous response cited invalid or missing chunk IDs. "
                    f"Cite ONLY from these exact chunk UUIDs: {allowed}"
                )

        metrics.inc("abstentions_total", reason="CITATION_VALIDATION_FAILED")
        return GroundedAnswerResult(
            answer=ABSTENTION_MESSAGE,
            citations=[],
            abstained=True,
            abstention_reason="CITATION_VALIDATION_FAILED",
        )
