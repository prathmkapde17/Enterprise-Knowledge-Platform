"""Upload validation: extension allowlist, magic-byte inspection, sanitization, checksum."""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from app.core.config import Settings
from app.core.errors import PayloadTooLargeError, UnsupportedMediaError, ValidationProblemError

_READ_CHUNK = 64 * 1024
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")

_EXT_TO_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".html": "text/html",
}


@dataclass(frozen=True)
class ValidatedUpload:
    sanitized_filename: str
    extension: str
    mime_type: str
    sha256: str
    data: bytes


def sanitize_filename(raw_name: str | None) -> str:
    if not raw_name:
        return "document.txt"
    # Strip any Windows or POSIX directory traversal prefix
    base = Path(raw_name.replace("\\", "/")).name
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip(". ")
    if not cleaned:
        return "document.txt"
    return cleaned[:255]


def _verify_file_signature(extension: str, data: bytes) -> None:
    if not data:
        raise ValidationProblemError("Uploaded file is empty.", code="EMPTY_UPLOAD")

    if extension == ".pdf":
        if not data.lstrip().startswith(b"%PDF-"):
            raise UnsupportedMediaError(
                "File extension is .pdf but content does not match PDF signature.",
                code="INVALID_FILE_SIGNATURE",
            )
        return

    if extension == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise UnsupportedMediaError(
                "File extension is .docx but content is not a valid ZIP/OOXML container.",
                code="INVALID_FILE_SIGNATURE",
            )
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" not in names:
                    raise UnsupportedMediaError(
                        "DOCX archive missing required word/document.xml.",
                        code="INVALID_FILE_SIGNATURE",
                    )
                if any(name.endswith("vbaProject.bin") for name in names):
                    raise UnsupportedMediaError(
                        "Macro-enabled DOCX files are rejected for security.",
                        code="UNSAFE_DOCUMENT_MACROS",
                    )
        except zipfile.BadZipFile as exc:
            raise UnsupportedMediaError(
                "Corrupted DOCX archive.", code="INVALID_FILE_SIGNATURE"
            ) from exc
        return

    if extension in {".txt", ".md", ".html"}:
        if b"\x00" in data[:4096]:
            raise UnsupportedMediaError(
                "Binary payload is not allowed for text/markdown/html files.",
                code="INVALID_FILE_SIGNATURE",
            )
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UnsupportedMediaError(
                "Text/Markdown/HTML uploads must be valid UTF-8.",
                code="INVALID_ENCODING",
            ) from exc
        return

    raise UnsupportedMediaError(f"Unsupported extension '{extension}'.", code="UNSUPPORTED_EXTENSION")


async def validate_upload(upload: UploadFile, settings: Settings) -> ValidatedUpload:
    sanitized = sanitize_filename(upload.filename)
    ext = Path(sanitized).suffix.lower()
    if ext not in settings.allowed_extension_set:
        raise UnsupportedMediaError(
            f"Extension '{ext or '<none>'}' is not permitted.",
            code="UNSUPPORTED_EXTENSION",
        )

    parts: list[bytes] = []
    total = 0
    while chunk := await upload.read(_READ_CHUNK):
        total += len(chunk)
        if total > settings.max_upload_bytes:
            raise PayloadTooLargeError(
                f"Upload exceeds maximum allowed size of {settings.max_upload_bytes} bytes.",
                code="UPLOAD_TOO_LARGE",
            )
        parts.append(chunk)

    data = b"".join(parts)
    _verify_file_signature(ext, data)
    digest = hashlib.sha256(data).hexdigest()
    mime_type = _EXT_TO_MIME.get(ext, "application/octet-stream")
    return ValidatedUpload(
        sanitized_filename=sanitized,
        extension=ext,
        mime_type=mime_type,
        sha256=digest,
        data=data,
    )
