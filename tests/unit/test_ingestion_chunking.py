"""Unit tests for M3 parsing, Docling block extraction, and parent/child/table chunking."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import ClassVar

from app.ingestion.chunking import build_chunks_for_version
from app.ingestion.docling_parser import extract_blocks_from_docling_document
from app.ingestion.parser_adapter import FallbackParser


def test_markdown_parsing_and_table_header_preservation() -> None:
    rows = "\n".join(f"| Item {i} | ${i * 10} | Approved |" for i in range(1, 45))
    md = f"""# Finance Policy

## Spending Limits

All expenses require manager approval. Each department maintains quarterly caps.

| Item | Limit | Status |
| --- | --- | --- |
{rows}
"""
    parser = FallbackParser()
    parsed = parser.parse(md.encode("utf-8"), "finance.md")
    assert parsed.title == "Finance Policy"
    assert any(b.block_type == "table" for b in parsed.blocks)

    chunks = build_chunks_for_version(
        parsed,
        tenant_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        child_size_tokens=120,
        overlap_tokens=20,
        parent_size_tokens=1600,
    )
    table_chunks = [c for c in chunks if c.chunk_type == "table"]
    assert len(table_chunks) >= 2
    for tc in table_chunks:
        assert "| Item | Limit | Status |" in tc.content
        assert tc.parent_chunk_id is not None
        assert tc.section_path == ("Finance Policy", "Spending Limits")


def test_docling_document_extraction_preserves_pages_and_tables() -> None:
    @dataclass
    class _Prov:
        page_no: int

    @dataclass
    class _Item:
        label: str
        text: str = ""
        prov: list | None = None

        def export_to_markdown(self, doc=None) -> str:
            return "| ColA | ColB |\n| --- | --- |\n| 1 | 2 |"

    class _FakeDoc:
        name = "synthetic_handbook"
        pages: ClassVar[dict[int, object]] = {1: object(), 2: object()}

        def iterate_items(self):
            yield _Item(label="section_header", text="1. Access Control", prov=[_Prov(1)]), 1
            yield _Item(label="text", text="Viewers may read approved docs.", prov=[_Prov(1)]), 1
            yield _Item(label="table", prov=[_Prov(2)]), 1

    parsed = extract_blocks_from_docling_document(_FakeDoc(), default_title="Fallback")
    assert parsed.page_count == 2
    assert parsed.blocks[0].block_type == "heading"
    assert parsed.blocks[1].page_start == 1
    assert parsed.blocks[2].block_type == "table"
    assert parsed.blocks[2].page_start == 2
    assert parsed.blocks[2].section_path == ("1. Access Control",)
