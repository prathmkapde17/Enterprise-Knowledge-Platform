"""Normalized document parser protocol and fallback format parsers."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Protocol


class DocumentParseError(Exception):
    def __init__(self, message: str, *, code: str = "PARSE_FAILED") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ParsedBlock:
    block_id: str
    block_type: str  # heading | paragraph | table | list
    text: str
    page_start: int | None
    page_end: int | None
    section_path: tuple[str, ...]
    order: int
    table_id: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    page_count: int | None
    parser_name: str
    parser_version: str
    blocks: list[ParsedBlock]


class DocumentParser(Protocol):
    def supports(self, extension: str) -> bool: ...
    def parse(self, data: bytes, filename: str, *, max_pages: int = 300) -> ParsedDocument: ...


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "stdlib"


_MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def _parse_markdown_lines(lines: list[str], *, page_no: int | None) -> tuple[list[ParsedBlock], str | None]:
    blocks: list[ParsedBlock] = []
    stack: list[tuple[int, str]] = []
    para_buf: list[str] = []
    table_buf: list[str] = []
    doc_title: str | None = None
    order = 0
    table_seq = 0

    def _section_tuple() -> tuple[str, ...]:
        return tuple(h for _, h in stack)

    def _flush_para() -> None:
        nonlocal order
        if not para_buf:
            return
        text = "\n".join(para_buf).strip()
        para_buf.clear()
        if text:
            blocks.append(
                ParsedBlock(
                    block_id=f"b-{order}",
                    block_type="paragraph",
                    text=text,
                    page_start=page_no,
                    page_end=page_no,
                    section_path=_section_tuple(),
                    order=order,
                )
            )
            order += 1

    def _flush_table() -> None:
        nonlocal order, table_seq
        if not table_buf:
            return
        text = "\n".join(table_buf).strip()
        table_buf.clear()
        if text:
            table_seq += 1
            blocks.append(
                ParsedBlock(
                    block_id=f"b-{order}",
                    block_type="table",
                    text=text,
                    page_start=page_no,
                    page_end=page_no,
                    section_path=_section_tuple(),
                    order=order,
                    table_id=f"t-{page_no or 1}-{table_seq}",
                )
            )
            order += 1

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            _flush_table()
            _flush_para()
            continue

        m = _MD_HEADING_RE.match(line)
        if m:
            _flush_table()
            _flush_para()
            level = len(m.group(1))
            heading = m.group(2).strip()
            if doc_title is None and level == 1:
                doc_title = heading
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
            blocks.append(
                ParsedBlock(
                    block_id=f"b-{order}",
                    block_type="heading",
                    text=heading,
                    page_start=page_no,
                    page_end=page_no,
                    section_path=_section_tuple(),
                    order=order,
                )
            )
            order += 1
            continue

        if stripped.startswith("|") and stripped.endswith("|") or _TABLE_SEP_RE.match(stripped):
            _flush_para()
            table_buf.append(stripped)
            continue

        _flush_table()
        para_buf.append(stripped)

    _flush_table()
    _flush_para()
    return blocks, doc_title


class _SimpleHTMLTextParser(HTMLParser):
    SKIP_TAGS = frozenset({"script", "style", "head", "meta", "link", "noscript"})

    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self._lines: list[str] = []
        self._cur: list[str] = []
        self._heading_level: int | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip += 1
        elif self._skip == 0 and t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush_cur()
            self._heading_level = int(t[1])
        elif self._skip == 0 and t in {"p", "li", "tr", "div", "br"}:
            self._flush_cur()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip > 0:
            self._skip -= 1
        elif self._skip == 0 and t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush_cur()
            self._heading_level = None
        elif self._skip == 0 and t in {"p", "li", "tr"}:
            self._flush_cur()

    def handle_data(self, data: str) -> None:
        if self._skip == 0:
            cleaned = data.strip()
            if cleaned:
                self._cur.append(cleaned)

    def _flush_cur(self) -> None:
        if not self._cur:
            return
        text = " ".join(self._cur).strip()
        self._cur.clear()
        if not text:
            return
        if self._heading_level is not None:
            self._lines.append(f"{'#' * self._heading_level} {text}")
        else:
            self._lines.append(text)

    def lines(self) -> list[str]:
        self._flush_cur()
        return self._lines


class FallbackParser:
    """Layout-preserving fallback parser for PDF, DOCX, Markdown, TXT, and HTML."""

    _SUPPORTED = frozenset({".pdf", ".docx", ".md", ".txt", ".html"})

    def supports(self, extension: str) -> bool:
        return extension.lower() in self._SUPPORTED

    def parse(self, data: bytes, filename: str, *, max_pages: int = 300) -> ParsedDocument:
        ext = Path(filename).suffix.lower()
        stem_title = Path(filename).stem.replace("_", " ").replace("-", " ").strip() or "Document"

        if ext in {".md", ".txt"}:
            text = data.decode("utf-8", errors="replace")
            blocks, found_title = _parse_markdown_lines(text.splitlines(), page_no=1)
            return ParsedDocument(
                title=found_title or stem_title,
                page_count=1,
                parser_name="markdown_text",
                parser_version="1.0",
                blocks=blocks,
            )

        if ext == ".html":
            parser = _SimpleHTMLTextParser()
            parser.feed(data.decode("utf-8", errors="replace"))
            blocks, found_title = _parse_markdown_lines(parser.lines(), page_no=1)
            return ParsedDocument(
                title=found_title or stem_title,
                page_count=1,
                parser_name="html_parser",
                parser_version="stdlib",
                blocks=blocks,
            )

        if ext == ".pdf":
            return self._parse_pdf(data, stem_title, max_pages=max_pages)

        if ext == ".docx":
            return self._parse_docx(data, stem_title)

        raise DocumentParseError(f"Unsupported extension '{ext}'", code="UNSUPPORTED_EXTENSION")

    @staticmethod
    def _parse_pdf(data: bytes, default_title: str, *, max_pages: int) -> ParsedDocument:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise DocumentParseError("Encrypted PDFs are not supported.", code="ENCRYPTED_DOCUMENT")
            page_count = len(reader.pages)
            if page_count > max_pages:
                raise DocumentParseError(
                    f"PDF has {page_count} pages, exceeding limit of {max_pages}.",
                    code="PAGE_LIMIT_EXCEEDED",
                )
        except DocumentParseError:
            raise
        except (PdfReadError, OSError, ValueError, RuntimeError) as exc:
            raise DocumentParseError("Corrupted or unreadable PDF.", code="CORRUPT_PDF") from exc

        meta_title = reader.metadata.title if reader.metadata else None
        title = str(meta_title).strip() if meta_title else default_title

        all_blocks: list[ParsedBlock] = []
        order = 0
        for idx, page in enumerate(reader.pages, start=1):
            raw_text = page.extract_text() or ""
            page_blocks, _ = _parse_markdown_lines(raw_text.splitlines(), page_no=idx)
            for b in page_blocks:
                all_blocks.append(
                    ParsedBlock(
                        block_id=f"b-{order}",
                        block_type=b.block_type,
                        text=b.text,
                        page_start=idx,
                        page_end=idx,
                        section_path=b.section_path,
                        order=order,
                        table_id=b.table_id,
                    )
                )
                order += 1

        return ParsedDocument(
            title=title or default_title,
            page_count=page_count,
            parser_name="pypdf",
            parser_version=_pkg_version("pypdf"),
            blocks=all_blocks,
        )

    @staticmethod
    def _parse_docx(data: bytes, default_title: str) -> ParsedDocument:
        import docx
        from docx.document import Document as DocxDocument
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        try:
            doc: DocxDocument = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise DocumentParseError("Corrupted or unreadable DOCX.", code="CORRUPT_DOCX") from exc

        blocks: list[ParsedBlock] = []
        stack: list[tuple[int, str]] = []
        order = 0
        table_seq = 0
        doc_title: str | None = None

        for child in doc.element.body.iterchildren():
            if isinstance(child, CT_P):
                para = Paragraph(child, doc)
                txt = para.text.strip()
                if not txt:
                    continue
                style_name = (para.style.name if para.style else "") or ""
                if style_name.lower().startswith("heading"):
                    digits = "".join(ch for ch in style_name if ch.isdigit())
                    level = int(digits) if digits else 1
                    if doc_title is None and level == 1:
                        doc_title = txt
                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    stack.append((level, txt))
                    blocks.append(
                        ParsedBlock(
                            block_id=f"b-{order}",
                            block_type="heading",
                            text=txt,
                            page_start=1,
                            page_end=1,
                            section_path=tuple(h for _, h in stack),
                            order=order,
                        )
                    )
                else:
                    blocks.append(
                        ParsedBlock(
                            block_id=f"b-{order}",
                            block_type="paragraph",
                            text=txt,
                            page_start=1,
                            page_end=1,
                            section_path=tuple(h for _, h in stack),
                            order=order,
                        )
                    )
                order += 1
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, doc)
                md_rows: list[str] = []
                for r_idx, row in enumerate(tbl.rows):
                    cells = [c.text.replace("\n", " ").strip() for c in row.cells]
                    md_rows.append("| " + " | ".join(cells) + " |")
                    if r_idx == 0:
                        md_rows.append("| " + " | ".join("---" for _ in cells) + " |")
                if md_rows:
                    table_seq += 1
                    blocks.append(
                        ParsedBlock(
                            block_id=f"b-{order}",
                            block_type="table",
                            text="\n".join(md_rows),
                            page_start=1,
                            page_end=1,
                            section_path=tuple(h for _, h in stack),
                            order=order,
                            table_id=f"t-1-{table_seq}",
                        )
                    )
                    order += 1

        return ParsedDocument(
            title=doc_title or default_title,
            page_count=1,
            parser_name="python-docx",
            parser_version=_pkg_version("python-docx"),
            blocks=blocks,
        )
