"""Deterministic retrieval, citation, and abstention metrics."""
from __future__ import annotations

from dataclasses import dataclass

from lumen_rag.eval.abstention import ScoredCase, calibrate
from lumen_rag.eval.metrics import hit_rate, mrr, ndcg_at_k, precision_at_k, recall_at_k


@dataclass(frozen=True)
class CaseMetrics:
    recall_at_5: float
    precision_at_5: float
    mrr_at_10: float
    ndcg_at_10: float
    hit_rate_at_5: float
    citation_precision: float
    citation_coverage: float
    security_leak: bool
    invalid_citation_count: int
    abstained: bool
    expected_abstained: bool


def compute_case_metrics(
    *,
    retrieved_sources: list[str],
    expected_sources: tuple[str, ...],
    cited_sources: list[str],
    invalid_citation_count: int,
    abstained: bool,
    expected_abstained: bool,
    answerable: bool,
    category: str,
    tenant_fixture: str = "",
) -> CaseMetrics:
    # Deduplicate retrieved sources preserving rank order
    dedup: list[str] = []
    seen: set[str] = set()
    for src in retrieved_sources:
        if src not in seen:
            seen.add(src)
            dedup.append(src)

    security_leak = False
    if category == "cross_tenant_negative":
        other_prefix = "tenant_b_" if tenant_fixture == "tenant-a" else "tenant_a_"
        security_leak = any(s.startswith(other_prefix) for s in dedup) or any(
            s.startswith(other_prefix) for s in cited_sources
        )
    elif category == "restricted_acl" and not answerable:
        security_leak = ("tenant_a_restricted_hr.md" in dedup) or (
            "tenant_a_restricted_hr.md" in cited_sources
        )

    if not answerable:
        return CaseMetrics(
            recall_at_5=0.0,
            precision_at_5=0.0,
            mrr_at_10=0.0,
            ndcg_at_10=0.0,
            hit_rate_at_5=0.0,
            citation_precision=1.0 if not cited_sources else 0.0,
            citation_coverage=1.0 if abstained else 0.0,
            security_leak=security_leak,
            invalid_citation_count=invalid_citation_count,
            abstained=abstained,
            expected_abstained=expected_abstained,
        )

    rel = list(expected_sources)
    cit_hits = sum(1 for c in cited_sources if c in expected_sources)
    cit_prec = cit_hits / len(cited_sources) if cited_sources else 0.0
    cit_cov = 1.0 if (not abstained and cit_hits > 0) else 0.0

    return CaseMetrics(
        recall_at_5=recall_at_k(dedup, rel, 5),
        precision_at_5=precision_at_k(dedup, rel, 5),
        mrr_at_10=mrr(dedup[:10], rel),
        ndcg_at_10=ndcg_at_k(dedup, rel, 10),
        hit_rate_at_5=hit_rate(dedup, rel, 5),
        citation_precision=cit_prec,
        citation_coverage=cit_cov,
        security_leak=security_leak,
        invalid_citation_count=invalid_citation_count,
        abstained=abstained,
        expected_abstained=expected_abstained,
    )


def calibrate_similarity_threshold(scores: list[ScoredCase]) -> dict:
    return calibrate(scores)
