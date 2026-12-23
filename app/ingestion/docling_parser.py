"""Docling layout-aware parser adapter with automatic fallback."""
from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.ingestion.parser_adapter import (
    DocumentParseError,
    DocumentParser,
    FallbackParser,
    ParsedBlock,
    ParsedDocument,
)

_DOCLING_EXTS = frozenset({".pdf", ".docx", ".html"})


def is_docling_available() -> bool:
    try:
        import docling  # noqa: F401
        return True
    except ImportError:
        return False


@lru_cache(maxsize=1)
def _get_converter() -> Any:
    from docling.document_converter import DocumentConverter

    return DocumentConverter()


def extract_blocks_from_docling_document(
    doc: Any,
    *,
    default_title: str,
    max_pages: int = 300,
) -> ParsedDocument:
    """Convert a DoclingDocument into normalized ParsedBlocks preserving page & table provenance."""
    pages = getattr(doc, "pages", None)
    page_count = len(pages) if pages else None
    if page_count is not None and page_count > max_pages:
        raise DocumentParseError(
            f"Document has {page_count} pages, exceeding limit of {max_pages}.",
            code="PAGE_LIMIT_EXCEEDED",
        )

    blocks: list[ParsedBlock] = []
    section_stack: list[str] = []
    order = 0
    table_seq = 0
    doc_title = getattr(doc, "name", None) or default_title

    for item, level in doc.iterate_items():
        label = str(getattr(item, "label", "")).lower()
        prov = getattr(item, "prov", None) or []
        page_nos = [int(p.page_no) for p in prov if getattr(p, "page_no", None) is not None]
        page_start = min(page_nos) if page_nos else None
        page_end = max(page_nos) if page_nos else page_start

        if "table" in label and hasattr(item, "export_to_markdown"):
            text = str(item.export_to_markdown(doc=doc)).strip()
            if text:
                table_seq += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"b-{order}",
                        block_type="table",
                        text=text,
                        page_start=page_start,
                        page_end=page_end,
                        section_path=tuple(section_stack),
                        order=order,
                        table_id=f"t-{page_start or 1}-{table_seq}",
                    )
                )
                order += 1
            continue

        text = str(getattr(item, "text", "") or "").strip()
        if not text:
            continue

        if "header" in label or "title" in label:
            depth = max(1, int(level or 1))
            section_stack = section_stack[: depth - 1] + [text]
            if depth == 1 and doc_title == default_title:
                doc_title = text
            block_type = "heading"
        elif "list" in label:
            block_type = "list"
        else:
            block_type = "paragraph"

        blocks.append(
            ParsedBlock(
                block_id=f"b-{order}",
                block_type=block_type,
                text=text,
                page_start=page_start,
                page_end=page_end,
                section_path=tuple(section_stack),
                order=order,
            )
        )
        order += 1

    try:
        ver = version("docling")
    except PackageNotFoundError:
        ver = "unknown"

    return ParsedDocument(
        title=str(doc_title),
        page_count=page_count,
        parser_name="docling",
        parser_version=ver,
        blocks=blocks,
    )


class DoclingParser:
    """Docling adapter that safely falls back when docling isn't installed or for plain text."""

    def __init__(self, *, fallback: FallbackParser | None = None) -> None:
        self._fallback = fallback or FallbackParser()

    def supports(self, extension: str) -> bool:
        return self._fallback.supports(extension)

    def parse(self, data: bytes, filename: str, *, max_pages: int = 300) -> ParsedDocument:
        ext = Path(filename).suffix.lower()
        if ext not in _DOCLING_EXTS or not is_docling_available():
            return self._fallback.parse(data, filename, max_pages=max_pages)

        # Write and close temp file before passing path to Docling (Windows safe!).
        fd, tmp_path = tempfile.mkstemp(suffix=ext)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            result = _get_converter().convert(tmp_path)
            stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip() or "Document"
            return extract_blocks_from_docling_document(
                result.document, default_title=stem, max_pages=max_pages
            )
        finally:
            Path(tmp_path).unlink(missing_ok=True)


def build_document_parser(settings: Settings) -> DocumentParser:
    fallback = FallbackParser()
    if settings.doc_parser == "docling":
        return DoclingParser(fallback=fallback)
    return fallback
