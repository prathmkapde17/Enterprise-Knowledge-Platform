"""Deterministic evaluation runner over golden JSONL cases."""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Document
from app.db.session import tenant_transaction
from app.evaluation.datasets import GoldenEvalCase
from app.evaluation.metrics import CaseMetrics, compute_case_metrics
from app.retrieval.contracts import RetrievalMode
from app.security.principal import RequestPrincipal
from app.services.query_service import QueryService


@dataclass(frozen=True)
class CaseRunOutput:
    case: GoldenEvalCase
    metrics: CaseMetrics
    latency_ms: int
    abstained: bool
    citations_count: int


@dataclass(frozen=True)
class EvaluationSuiteReport:
    aggregate: dict[str, Any]
    cases: list[CaseRunOutput]


async def _load_doc_filename_map(
    session_factory: async_sessionmaker[AsyncSession],
    principals: list[RequestPrincipal],
) -> dict[UUID, str]:
    doc_map: dict[UUID, str] = {}
    seen_tenants: set[UUID] = set()
    for p in principals:
        if p.tenant_id in seen_tenants:
            continue
        seen_tenants.add(p.tenant_id)
        async with tenant_transaction(
            session_factory, tenant_id=p.tenant_id, user_id=p.user_id
        ) as session:
            rows = (
                await session.execute(
                    select(Document.id, Document.original_filename).where(
                        Document.tenant_id == p.tenant_id,
                        Document.deleted_at.is_(None),
                    )
                )
            ).all()
            for doc_id, original_filename in rows:
                doc_map[UUID(str(doc_id))] = str(original_filename)
    return doc_map


async def run_evaluation_suite(
    *,
    cases: list[GoldenEvalCase],
    principals_by_fixture: dict[str, RequestPrincipal],
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    retrieval_mode: RetrievalMode = "hybrid",
    query_service: QueryService | None = None,
) -> EvaluationSuiteReport:
    q_svc = query_service or QueryService(session_factory=session_factory, settings=settings)
    doc_filenames = await _load_doc_filename_map(
        session_factory, list(principals_by_fixture.values())
    )

    outputs: list[CaseRunOutput] = []
    latencies: list[int] = []

    for case in cases:
        fixture_key = f"{case.tenant_fixture}/{case.user_fixture}"
        principal = principals_by_fixture.get(fixture_key)
        if principal is None:
            raise ValueError(f"Missing principal fixture for '{fixture_key}' (case '{case.case_id}')")

        t0 = time.perf_counter()
        resp, retrieval, grounded = await q_svc.run_query(
            principal=principal,
            question=case.question,
            top_k=5,
            retrieval_mode=retrieval_mode,
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        latencies.append(elapsed_ms)

        retrieved_sources = [
            doc_filenames.get(ch.document_id, ch.document_title) for ch in retrieval.chunks
        ]
        cited_sources = [
            doc_filenames.get(cit.document_id, cit.document_title) for cit in resp.citations
        ]
        allowed_ids = {c.chunk_id for c in retrieval.chunks}
        invalid_cits = sum(1 for cit in grounded.citations if cit.chunk_id not in allowed_ids)

        cm = compute_case_metrics(
            retrieved_sources=retrieved_sources,
            expected_sources=case.expected_sources,
            cited_sources=cited_sources,
            invalid_citation_count=invalid_cits,
            abstained=resp.abstained,
            expected_abstained=case.expected_abstained,
            answerable=case.answerable,
            category=case.category,
            tenant_fixture=case.tenant_fixture,
        )
        outputs.append(
            CaseRunOutput(
                case=case,
                metrics=cm,
                latency_ms=elapsed_ms,
                abstained=resp.abstained,
                citations_count=len(resp.citations),
            )
        )

    answerable_out = [o for o in outputs if o.case.answerable]
    unanswerable_out = [o for o in outputs if not o.case.answerable]

    n_ans = max(1, len(answerable_out))
    n_unans = max(1, len(unanswerable_out))

    false_refusal = (
        sum(1 for o in answerable_out if o.abstained) / n_ans if answerable_out else 0.0
    )
    false_accept = (
        sum(1 for o in unanswerable_out if not o.abstained) / n_unans if unanswerable_out else 0.0
    )

    cross_leaks = sum(
        1
        for o in outputs
        if o.case.category == "cross_tenant_negative" and o.metrics.security_leak
    )
    acl_leaks = sum(
        1
        for o in outputs
        if o.case.category == "restricted_acl" and o.metrics.security_leak
    )
    invalid_citations = sum(o.metrics.invalid_citation_count for o in outputs)

    sorted_lat = sorted(latencies)
    p50_ms = int(statistics.median(sorted_lat)) if sorted_lat else 0
    p95_idx = min(len(sorted_lat) - 1, max(0, int(0.95 * len(sorted_lat)))) if sorted_lat else 0
    p95_ms = int(sorted_lat[p95_idx]) if sorted_lat else 0

    aggregate = {
        "total_cases": len(outputs),
        "answerable_cases": len(answerable_out),
        "unanswerable_cases": len(unanswerable_out),
        "recall_at_5": round(sum(o.metrics.recall_at_5 for o in answerable_out) / n_ans, 4),
        "precision_at_5": round(sum(o.metrics.precision_at_5 for o in answerable_out) / n_ans, 4),
        "mrr_at_10": round(sum(o.metrics.mrr_at_10 for o in answerable_out) / n_ans, 4),
        "ndcg_at_10": round(sum(o.metrics.ndcg_at_10 for o in answerable_out) / n_ans, 4),
        "hit_rate_at_5": round(sum(o.metrics.hit_rate_at_5 for o in answerable_out) / n_ans, 4),
        "citation_precision": round(
            sum(o.metrics.citation_precision for o in answerable_out) / n_ans, 4
        ),
        "citation_coverage": round(
            sum(o.metrics.citation_coverage for o in answerable_out) / n_ans, 4
        ),
        "abstention_false_refusal_rate": round(false_refusal, 4),
        "abstention_false_accept_rate": round(false_accept, 4),
        "cross_tenant_leaks": cross_leaks,
        "acl_leaks": acl_leaks,
        "invalid_citations": invalid_citations,
        "latency_p50_ms": p50_ms,
        "latency_p95_ms": p95_ms,
    }
    return EvaluationSuiteReport(aggregate=aggregate, cases=outputs)
