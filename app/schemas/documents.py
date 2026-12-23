"""Pydantic schemas for documents, versions, ACL grants, and ingestion jobs."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

VisibilityKind = Literal["tenant", "restricted"]
SubjectKind = Literal["role", "user"]
PermissionKind = Literal["read"]


class AccessGrantInput(BaseModel):
    subject_type: SubjectKind
    subject_id: str = Field(min_length=1, max_length=80)
    permission: PermissionKind = "read"


class AccessGrantSummary(BaseModel):
    id: UUID
    subject_type: SubjectKind
    subject_id: str
    permission: PermissionKind
    created_at: datetime


class UpdateDocumentAccessRequest(BaseModel):
    visibility: VisibilityKind
    grants: list[AccessGrantInput] = Field(default_factory=list)


class UploadAcceptedResponse(BaseModel):
    document_id: UUID
    version_id: UUID
    job_id: UUID
    status: str
    status_url: str


class DocumentSummary(BaseModel):
    id: UUID
    title: str
    original_filename: str
    mime_type: str
    extension: str
    visibility: VisibilityKind
    status: str
    current_version_id: UUID | None = None
    current_version_number: int | None = None
    page_count: int | None = None
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentSummary]
    next_cursor: str | None = None


class DocumentDetailResponse(DocumentSummary):
    sha256: str
    grants: list[AccessGrantSummary] = Field(default_factory=list)


class DocumentVersionSummary(BaseModel):
    id: UUID
    version_number: int
    status: str
    parser_name: str
    parser_version: str
    embedding_model: str
    embedding_dimension: int
    page_count: int | None = None
    error_code: str | None = None
    created_at: datetime
    indexed_at: datetime | None = None


class DocumentVersionsResponse(BaseModel):
    document_id: UUID
    items: list[DocumentVersionSummary]


class IngestionJobResponse(BaseModel):
    job_id: UUID
    document_id: UUID
    document_version_id: UUID
    status: str
    stage: str
    progress: int
    attempt_count: int
    error_code: str | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class PagePreviewBlock(BaseModel):
    chunk_id: UUID
    chunk_type: str
    content: str
    page_start: int | None = None
    page_end: int | None = None
    section_path: list[str] = Field(default_factory=list)


class DocumentPagePreviewResponse(BaseModel):
    document_id: UUID
    version_id: UUID
    document_title: str
    version_number: int
    page_number: int
    blocks: list[PagePreviewBlock]
