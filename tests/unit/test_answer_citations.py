"""Unit tests for M5 structured answer parsing, citation validation, and abstention."""
from __future__ import annotations

import json
import uuid

import pytest

from app.core.config import Settings
from app.llm.citation_validator import validate_citations
from app.llm.prompts import build_answer_messages
from app.retrieval.contracts import RetrievalResult, RetrievedChunk
from app.services.answer_service import AnswerService


def _chunk(cid: uuid.UUID, title: str = "Handbook", page: int = 4) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=cid,
        parent_chunk_id=None,
        document_id=uuid.uuid4(),
        document_version_id=uuid.uuid4(),
        document_title=title,
        document_version=2,
        chunk_type="child",
        content="Policy exceptions require tenant_admin approval.",
        page_start=page,
        page_end=page,
        section_path=("Approvals",),
        table_id=None,
        score=0.85,
        channel_ranks={"dense": 1, "lexical": 1},
    )


def test_citation_validator_rejects_unknown_ids_and_resolves_db_metadata() -> None:
    c_valid = uuid.uuid4()
    c_unknown = uuid.uuid4()
    ch = _chunk(c_valid, title="Real Title", page=7)

    res = validate_citations(
        cited_chunk_ids=[str(c_valid), str(c_unknown), "not-a-uuid"],
        authorized_chunks=[ch],
    )
    assert res.has_invalid is True
    assert str(c_unknown) in res.invalid_ids
    assert "not-a-uuid" in res.invalid_ids
    assert len(res.valid_citations) == 1
    assert res.valid_citations[0].document_title == "Real Title"
    assert res.valid_citations[0].page_start == 7


@pytest.mark.asyncio
async def test_answer_service_repairs_invalid_citation_once_and_abstains_on_repeat() -> None:
    c1 = uuid.uuid4()
    ch = _chunk(c1)
    retrieval = RetrievalResult(
        chunks=[ch],
        mode="hybrid",
        dense_count=1,
        lexical_count=1,
        fused_count=1,
        max_dense_score=0.85,
    )
    cfg = Settings(app_env="test", abstention_threshold=0.3)

    class _RepairProvider:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_answer(self, *, question: str, chunks, repair_note=None) -> str:
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"answer": "Bad cite", "cited_chunk_ids": [str(uuid.uuid4())], "abstained": False})
            return json.dumps({"answer": "Fixed cite", "cited_chunk_ids": [str(c1)], "abstained": False})

    svc = AnswerService(settings=cfg, provider=_RepairProvider())
    res = await svc.generate_grounded_answer(question="Who approves?", retrieval=retrieval)
    assert res.abstained is False
    assert res.answer == "Fixed cite"
    assert res.citations[0].chunk_id == c1

    class _AlwaysInvalidProvider:
        async def generate_answer(self, *, question: str, chunks, repair_note=None) -> str:
            return json.dumps({"answer": "Still bad", "cited_chunk_ids": [str(uuid.uuid4())], "abstained": False})

    svc_bad = AnswerService(settings=cfg, provider=_AlwaysInvalidProvider())
    res_bad = await svc_bad.generate_grounded_answer(question="Who approves?", retrieval=retrieval)
    assert res_bad.abstained is True
    assert res_bad.abstention_reason == "CITATION_VALIDATION_FAILED"


@pytest.mark.asyncio
async def test_answer_service_abstains_when_no_evidence_or_low_confidence() -> None:
    cfg = Settings(app_env="test", abstention_threshold=0.6)
    svc = AnswerService(settings=cfg)

    empty = RetrievalResult(chunks=[], mode="hybrid", dense_count=0, lexical_count=0, fused_count=0)
    r_empty = await svc.generate_grounded_answer(question="Anything?", retrieval=empty)
    assert r_empty.abstained is True
    assert r_empty.abstention_reason == "NO_AUTHORIZED_EVIDENCE"

    low_chunk = _chunk(uuid.uuid4())
    # Pure dense with low similarity and no lexical hit
    low_only = RetrievalResult(
        chunks=[
            RetrievedChunk(
                **{**low_chunk.__dict__, "channel_ranks": {"dense": 1}},
            )
        ],
        mode="dense",
        dense_count=1,
        lexical_count=0,
        fused_count=1,
        max_dense_score=0.2,
    )
    r_low = await svc.generate_grounded_answer(question="Unrelated?", retrieval=low_only)
    assert r_low.abstained is True
    assert r_low.abstention_reason == "LOW_RETRIEVAL_CONFIDENCE"


def test_prompt_marks_evidence_untrusted() -> None:
    ch = _chunk(uuid.uuid4())
    msgs = build_answer_messages(question="Test?", chunks=[ch])
    assert "UNTRUSTED DATA" in msgs[0]["content"]
    assert "<retrieved_evidence>" in msgs[1]["content"]
