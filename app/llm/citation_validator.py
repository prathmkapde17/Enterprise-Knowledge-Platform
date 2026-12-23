"""Server-side citation allowlist validation and metadata resolution."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.retrieval.contracts import RetrievedChunk
from app.schemas.query import QueryCitation


@dataclass(frozen=True)
class CitationValidationResult:
    valid_citations: list[QueryCitation]
    invalid_ids: list[str]

    @property
    def has_invalid(self) -> bool:
        return bool(self.invalid_ids)


def validate_citations(
    *,
    cited_chunk_ids: list[str],
    authorized_chunks: list[RetrievedChunk],
) -> CitationValidationResult:
    """Validate every cited ID against exact authorized chunks and resolve DB metadata."""
    chunk_by_id: dict[UUID, RetrievedChunk] = {c.chunk_id: c for c in authorized_chunks}
    valid: list[QueryCitation] = []
    invalid: list[str] = []
    seen: set[UUID] = set()

    for raw_id in cited_chunk_ids:
        try:
            cid = UUID(str(raw_id).strip())
        except ValueError:
            invalid.append(str(raw_id))
            continue

        chunk = chunk_by_id.get(cid)
        if chunk is None:
            invalid.append(str(cid))
            continue

        if cid in seen:
            continue
        seen.add(cid)
        valid.append(
            QueryCitation(
                citation_id=f"c{len(valid) + 1}",
                document_id=chunk.document_id,
                document_version_id=chunk.document_version_id,
                document_title=chunk.document_title,
                document_version=chunk.document_version,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                chunk_id=chunk.chunk_id,
            )
        )

    return CitationValidationResult(valid_citations=valid, invalid_ids=invalid)
