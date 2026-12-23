"""Unit tests for M2 upload validation and local object storage safety."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi import UploadFile

from app.core.config import Settings
from app.core.errors import PayloadTooLargeError, UnsupportedMediaError
from app.ingestion.storage import LocalObjectStore
from app.ingestion.validation import sanitize_filename, validate_upload


def test_sanitize_filename_blocks_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename(r"C:\secret\folder\..\notes.md") == "notes.md"
    assert sanitize_filename("...") == "document.txt"


@pytest.mark.asyncio
async def test_validate_upload_rejects_bad_signatures_and_macros(tmp_path: Path) -> None:
    cfg = Settings(app_env="test", max_upload_bytes=2048)

    # Disguised executable as PDF
    fake_pdf = UploadFile(filename="policy.pdf", file=io.BytesIO(b"MZ_NOT_A_PDF"))
    with pytest.raises(UnsupportedMediaError):
        await validate_upload(fake_pdf, cfg)

    # Oversized upload
    big_txt = UploadFile(filename="big.txt", file=io.BytesIO(b"a" * 3000))
    with pytest.raises(PayloadTooLargeError):
        await validate_upload(big_txt, cfg)

    # Macro-enabled DOCX rejected
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("word/vbaProject.bin", b"macro-bytes")
    buf.seek(0)
    macro_docx = UploadFile(filename="evil.docx", file=buf)
    with pytest.raises(UnsupportedMediaError):
        await validate_upload(macro_docx, cfg)

    # Valid markdown passes
    ok_md = UploadFile(filename="handbook.md", file=io.BytesIO(b"# Policy\nApproved.\n"))
    validated = await validate_upload(ok_md, cfg)
    assert validated.extension == ".md"
    assert len(validated.sha256) == 64


@pytest.mark.asyncio
async def test_local_object_store_blocks_traversal(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path / "objects")
    with pytest.raises(ValueError):
        await store.put_bytes("../escape.txt", b"bad")

    await store.put_bytes("tenants/t1/doc.txt", b"hello")
    assert await store.exists("tenants/t1/doc.txt") is True
    assert await store.get_bytes("tenants/t1/doc.txt") == b"hello"
    await store.delete_object("tenants/t1/doc.txt")
    assert await store.exists("tenants/t1/doc.txt") is False
