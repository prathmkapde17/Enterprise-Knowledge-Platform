"""Section-aware parent/child and table-header-preserving chunker."""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field

from app.ingestion.parser_adapter import ParsedBlock, ParsedDocument

_CHUNK_UUID_NS = uuid.UUID("9f35b3d8-3081-40d4-9e87-9f8831823c10")
_SENT_RE = re.compile(r"(?<=[.!?])\s+")


def estimate_tokens(text: str) -> int:
    words = len(text.split())
    return max(1, int(words * 1.3)) if words else 0


def _split_sentences(text: str) -> list[str]:
    collapsed = re.sub(r"\s+", " ", text).strip()
    if not collapsed:
        return []
    return [s for s in _SENT_RE.split(collapsed) if s]


@dataclass(frozen=True)
class ChunkDraft:
    chunk_id: uuid.UUID
    parent_chunk_id: uuid.UUID | None
    ordinal: int
    chunk_type: str  # parent | child | table
    content: str
    content_hash: str
    page_start: int | None
    page_end: int | None
    section_path: tuple[str, ...]
    table_id: str | None
    token_count: int
    metadata: dict[str, object] = field(default_factory=dict)


def _deterministic_chunk_id(
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    ordinal: int,
    content_hash: str,
) -> uuid.UUID:
    key = f"{tenant_id}:{document_id}:{version_id}:{ordinal}:{content_hash}"
    return uuid.uuid5(_CHUNK_UUID_NS, key)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_table_preserving_headers(
    table_text: str,
    *,
    max_tokens: int,
) -> list[str]:
    lines = [ln for ln in table_text.splitlines() if ln.strip()]
    if len(lines) <= 2 or estimate_tokens(table_text) <= max_tokens:
        return [table_text.strip()]

    # Detect Markdown header + separator
    if len(lines) >= 2 and set(lines[1].replace("|", "").replace("-", "").replace(":", "").strip()) == set():
        header = lines[:2]
        rows = lines[2:]
    else:
        header = lines[:1]
        rows = lines[1:]

    chunks: list[str] = []
    cur_rows: list[str] = []
    header_tok = estimate_tokens("\n".join(header))
    cur_tok = header_tok

    for row in rows:
        r_tok = estimate_tokens(row)
        if cur_rows and cur_tok + r_tok > max_tokens:
            chunks.append("\n".join([*header, *cur_rows]))
            cur_rows = [row]
            cur_tok = header_tok + r_tok
        else:
            cur_rows.append(row)
            cur_tok += r_tok

    if cur_rows:
        chunks.append("\n".join([*header, *cur_rows]))
    return chunks or [table_text.strip()]


def _pack_text_children(
    text: str,
    *,
    child_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    sentences = _split_sentences(text)
    if not sentences:
        return []

    chunks: list[str] = []
    cur_sents: list[str] = []
    cur_tok = 0

    for sent in sentences:
        s_tok = estimate_tokens(sent)
        if cur_sents and cur_tok + s_tok > child_tokens:
            chunks.append(" ".join(cur_sents))
            # Carry tail sentences up to overlap_tokens
            carry: list[str] = []
            carry_tok = 0
            for prev in reversed(cur_sents):
                p_tok = estimate_tokens(prev)
                if carry and carry_tok + p_tok > overlap_tokens:
                    break
                carry.insert(0, prev)
                carry_tok += p_tok
                if carry_tok >= overlap_tokens:
                    break
            cur_sents = carry
            cur_tok = carry_tok
        cur_sents.append(sent)
        cur_tok += s_tok

    if cur_sents:
        chunks.append(" ".join(cur_sents))
    return chunks


def _flush_prose_blocks(
    prose_buf: list[ParsedBlock],
    *,
    drafts: list[ChunkDraft],
    ordinal: int,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    parent_id: uuid.UUID,
    p_start: int | None,
    p_end: int | None,
    sec_path: tuple[str, ...],
    doc_title: str,
    child_size_tokens: int,
    overlap_tokens: int,
) -> int:
    if not prose_buf:
        return ordinal
    combined = "\n".join(b.text for b in prose_buf)
    ps = [b.page_start for b in prose_buf if b.page_start is not None]
    pe = [b.page_end for b in prose_buf if b.page_end is not None]
    c_p_start = min(ps) if ps else p_start
    c_p_end = max(pe) if pe else p_end
    block_ids = [b.block_id for b in prose_buf]
    prose_buf.clear()

    for piece in _pack_text_children(
        combined, child_tokens=child_size_tokens, overlap_tokens=overlap_tokens
    ):
        c_hash = _sha256(piece)
        cid = _deterministic_chunk_id(
            tenant_id=tenant_id,
            document_id=document_id,
            version_id=version_id,
            ordinal=ordinal,
            content_hash=c_hash,
        )
        drafts.append(
            ChunkDraft(
                chunk_id=cid,
                parent_chunk_id=parent_id,
                ordinal=ordinal,
                chunk_type="child",
                content=piece,
                content_hash=c_hash,
                page_start=c_p_start,
                page_end=c_p_end,
                section_path=sec_path,
                table_id=None,
                token_count=estimate_tokens(piece),
                metadata={"document_title": doc_title, "block_ids": block_ids},
            )
        )
        ordinal += 1
    return ordinal


def build_chunks_for_version(
    parsed: ParsedDocument,
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    child_size_tokens: int = 700,
    overlap_tokens: int = 100,
    parent_size_tokens: int = 1600,
) -> list[ChunkDraft]:
    """Create parent and child/table chunks preserving provenance and table headers."""
    if not parsed.blocks:
        return []

    # Group blocks into logical section buckets capped by parent_size_tokens
    section_groups: list[list[ParsedBlock]] = []
    cur_group: list[ParsedBlock] = []
    cur_section: tuple[str, ...] | None = None
    cur_tokens = 0

    for blk in parsed.blocks:
        blk_tok = estimate_tokens(blk.text)
        section_changed = cur_section is not None and blk.section_path != cur_section
        exceeds_parent = cur_group and (cur_tokens + blk_tok > parent_size_tokens)
        if cur_group and (section_changed or exceeds_parent):
            section_groups.append(cur_group)
            cur_group = []
            cur_tokens = 0
        cur_group.append(blk)
        cur_section = blk.section_path
        cur_tokens += blk_tok
    if cur_group:
        section_groups.append(cur_group)

    drafts: list[ChunkDraft] = []
    ordinal = 0

    for grp in section_groups:
        parent_text = "\n\n".join(b.text for b in grp if b.text.strip()).strip()
        if not parent_text:
            continue

        pages_s = [b.page_start for b in grp if b.page_start is not None]
        pages_e = [b.page_end for b in grp if b.page_end is not None]
        p_start = min(pages_s) if pages_s else None
        p_end = max(pages_e) if pages_e else p_start
        sec_path = grp[0].section_path
        parent_hash = _sha256(parent_text)
        parent_id = _deterministic_chunk_id(
            tenant_id=tenant_id,
            document_id=document_id,
            version_id=version_id,
            ordinal=ordinal,
            content_hash=parent_hash,
        )
        drafts.append(
            ChunkDraft(
                chunk_id=parent_id,
                parent_chunk_id=None,
                ordinal=ordinal,
                chunk_type="parent",
                content=parent_text,
                content_hash=parent_hash,
                page_start=p_start,
                page_end=p_end,
                section_path=sec_path,
                table_id=None,
                token_count=estimate_tokens(parent_text),
                metadata={"document_title": parsed.title},
            )
        )
        ordinal += 1

        # Build child chunks within this parent group, separating tables from prose
        prose_buf: list[ParsedBlock] = []

        for blk in grp:
            if blk.block_type == "table":
                ordinal = _flush_prose_blocks(
                    prose_buf,
                    drafts=drafts,
                    ordinal=ordinal,
                    tenant_id=tenant_id,
                    document_id=document_id,
                    version_id=version_id,
                    parent_id=parent_id,
                    p_start=p_start,
                    p_end=p_end,
                    sec_path=sec_path,
                    doc_title=parsed.title,
                    child_size_tokens=child_size_tokens,
                    overlap_tokens=overlap_tokens,
                )
                for t_piece in _split_table_preserving_headers(blk.text, max_tokens=child_size_tokens):
                    c_hash = _sha256(t_piece)
                    cid = _deterministic_chunk_id(
                        tenant_id=tenant_id,
                        document_id=document_id,
                        version_id=version_id,
                        ordinal=ordinal,
                        content_hash=c_hash,
                    )
                    drafts.append(
                        ChunkDraft(
                            chunk_id=cid,
                            parent_chunk_id=parent_id,
                            ordinal=ordinal,
                            chunk_type="table",
                            content=t_piece,
                            content_hash=c_hash,
                            page_start=blk.page_start,
                            page_end=blk.page_end,
                            section_path=blk.section_path,
                            table_id=blk.table_id,
                            token_count=estimate_tokens(t_piece),
                            metadata={"document_title": parsed.title, "block_ids": [blk.block_id]},
                        )
                    )
                    ordinal += 1
            elif blk.block_type != "heading" or len(grp) == 1:
                prose_buf.append(blk)

        ordinal = _flush_prose_blocks(
            prose_buf,
            drafts=drafts,
            ordinal=ordinal,
            tenant_id=tenant_id,
            document_id=document_id,
            version_id=version_id,
            parent_id=parent_id,
            p_start=p_start,
            p_end=p_end,
            sec_path=sec_path,
            doc_title=parsed.title,
            child_size_tokens=child_size_tokens,
            overlap_tokens=overlap_tokens,
        )

    return drafts
