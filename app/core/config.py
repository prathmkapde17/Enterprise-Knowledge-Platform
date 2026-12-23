"""Typed application configuration with fail-fast validation."""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Runtime & role
    app_env: Literal["local", "test", "staging", "production"] = "local"
    app_role: Literal["api", "worker", "migration"] = "api"
    app_host: str = "0.0.0.0"
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_public_url: str = "http://localhost:8000"
    static_dir: str = "app/static"
    trust_proxy_headers: bool = False
    cors_allowed_origins: str = "http://localhost:5173,http://localhost:8000"

    # Database
    database_url: str = "postgresql+asyncpg://ekp_app:ekp_app_dev_password@localhost:5432/enterprise_knowledge"
    database_migration_url: str | None = None
    database_pool_size: int = Field(default=10, ge=1, le=100)
    database_max_overflow: int = Field(default=5, ge=0, le=50)

    # Redis & worker
    redis_url: str = "redis://localhost:6379/0"
    redis_queue_name: str = "document-ingestion"
    worker_concurrency: int = Field(default=1, ge=1, le=16)
    worker_lease_seconds: int = Field(default=120, ge=15, le=3600)
    worker_max_attempts: int = Field(default=3, ge=1, le=10)

    # Object storage
    object_store_kind: Literal["local", "s3", "gcs"] = "local"
    object_store_path: str = "./.data/objects"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "ekp-documents"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    gcs_bucket: str = ""
    gcs_project_id: str | None = None

    # Auth & security
    jwt_secret_key: str = "dev-only-change-me-use-at-least-32-random-bytes-here"
    jwt_issuer: str = "enterprise-knowledge-platform"
    jwt_audience: str = "enterprise-knowledge-api"
    jwt_access_ttl_minutes: int = Field(default=20, ge=1, le=120)
    password_hashing_scheme: Literal["argon2id"] = "argon2id"
    allow_self_registration: bool = True

    # Upload & ingestion
    max_upload_bytes: int = Field(default=25 * 1024 * 1024, ge=1024)
    max_document_pages: int = Field(default=300, ge=1)
    allowed_extensions: str = "pdf,docx,md,txt,html"
    doc_parser: Literal["docling", "fallback"] = "docling"
    chunk_size_tokens: int = Field(default=700, ge=50, le=4000)
    chunk_overlap_tokens: int = Field(default=100, ge=0, le=1000)
    parent_chunk_size_tokens: int = Field(default=1600, ge=200, le=8000)

    # Embeddings & retrieval
    embedding_provider: Literal["hashing", "fastembed", "openai"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = Field(default=384, ge=16, le=4096)
    reranker_model: str = ""
    retrieval_candidates_vector: int = Field(default=30, ge=1, le=200)
    retrieval_candidates_lexical: int = Field(default=30, ge=1, le=200)
    rrf_k: int = Field(default=60, ge=1, le=500)
    final_context_k: int = Field(default=5, ge=1, le=50)

    # LLM & abstention
    llm_base_url: str | None = None
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=45.0, gt=0.5, le=300.0)
    llm_max_output_tokens: int = Field(default=800, ge=64, le=8192)
    abstention_policy: Literal["similarity", "reader", "combined"] = "combined"
    abstention_threshold: float = Field(default=0.35, ge=0.0, le=1.0)

    # Rate limits
    rate_limit_login_per_minute: int = Field(default=15, ge=1)
    rate_limit_register_per_hour: int = Field(default=10, ge=1)
    rate_limit_query_per_minute: int = Field(default=30, ge=1)
    rate_limit_upload_per_hour: int = Field(default=20, ge=1)

    # Observability
    expose_metrics_endpoint: bool = True
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "enterprise-knowledge-api"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str | None = None
    trace_content_enabled: bool = False

    @field_validator("chunk_overlap_tokens")
    @classmethod
    def _validate_overlap(cls, v: int, info) -> int:
        chunk_size = info.data.get("chunk_size_tokens", 700)
        if v >= chunk_size:
            raise ValueError("chunk_overlap_tokens must be smaller than chunk_size_tokens")
        return v

    @model_validator(mode="after")
    def _validate_environment(self) -> Settings:
        # Cloud Run injects PORT; honor it over APP_PORT when present.
        injected_port = os.getenv("PORT")
        if injected_port and injected_port.isdigit():
            self.app_port = int(injected_port)

        if self.app_env in {"staging", "production"}:
            if (
                len(self.jwt_secret_key.encode("utf-8")) < 32
                or "dev-only-change-me" in self.jwt_secret_key
            ):
                raise ValueError("JWT_SECRET_KEY must be a >=32 byte secret in staging/production")
            origins = self.cors_origin_list
            if "*" in origins:
                raise ValueError("CORS_ALLOWED_ORIGINS cannot contain wildcard '*' in staging/production")
            if self.object_store_kind == "gcs" and not self.gcs_bucket:
                raise ValueError("GCS_BUCKET is required when OBJECT_STORE_KIND=gcs")
            if self.object_store_kind == "s3" and not self.s3_bucket:
                raise ValueError("S3_BUCKET is required when OBJECT_STORE_KIND=s3")

        return self

    @property
    def allowed_extension_set(self) -> frozenset[str]:
        return frozenset(
            f".{ext.strip().lower().lstrip('.')}"
            for ext in self.allowed_extensions.split(",")
            if ext.strip()
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def effective_migration_url(self) -> str:
        return self.database_migration_url or self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
