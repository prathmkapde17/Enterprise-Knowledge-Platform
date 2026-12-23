"""Object storage adapters (local filesystem, S3/MinIO, Google Cloud Storage)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Protocol
from uuid import UUID

from app.core.config import Settings


class ObjectStore(Protocol):
    async def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...
    async def get_bytes(self, key: str) -> bytes: ...
    async def delete_object(self, key: str) -> None: ...
    async def exists(self, key: str) -> bool: ...


def build_object_key(*, tenant_id: UUID, document_id: UUID, version_id: UUID) -> str:
    return f"tenants/{tenant_id}/documents/{document_id}/versions/{version_id}/source.bin"


class LocalObjectStore:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        clean = key.lstrip("/\\")
        target = (self._root / clean).resolve()
        if target != self._root and self._root not in target.parents:
            raise ValueError("Unsafe object key outside storage root")
        return target

    async def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        path = self._safe_path(key)
        await asyncio.to_thread(self._write_sync, path, data)

    @staticmethod
    def _write_sync(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def get_bytes(self, key: str) -> bytes:
        path = self._safe_path(key)
        return await asyncio.to_thread(path.read_bytes)

    async def delete_object(self, key: str) -> None:
        path = self._safe_path(key)
        await asyncio.to_thread(path.unlink, True)

    async def exists(self, key: str) -> bool:
        path = self._safe_path(key)
        return await asyncio.to_thread(path.is_file)


class S3ObjectStore:
    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        access_key: str = "",
        secret_key: str = "",
    ) -> None:
        import boto3
        from botocore.exceptions import ClientError

        self._bucket = bucket
        self._client_error = ClientError
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
        )

    async def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    async def get_bytes(self, key: str) -> bytes:
        def _get() -> bytes:
            resp = self._client.get_object(Bucket=self._bucket, Key=key)
            return bytes(resp["Body"].read())

        return await asyncio.to_thread(_get)

    async def delete_object(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def exists(self, key: str) -> bool:
        def _head() -> bool:
            try:
                self._client.head_object(Bucket=self._bucket, Key=key)
                return True
            except self._client_error:
                return False

        return await asyncio.to_thread(_head)


class GCSObjectStore:
    def __init__(self, *, bucket: str, project_id: str | None = None) -> None:
        from google.cloud import storage

        client = storage.Client(project=project_id)
        self._bucket = client.bucket(bucket)

    async def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        def _put() -> None:
            blob = self._bucket.blob(key)
            blob.upload_from_string(data, content_type=content_type)

        await asyncio.to_thread(_put)

    async def get_bytes(self, key: str) -> bytes:
        def _get() -> bytes:
            blob = self._bucket.blob(key)
            return bytes(blob.download_as_bytes())

        return await asyncio.to_thread(_get)

    async def delete_object(self, key: str) -> None:
        def _del() -> None:
            blob = self._bucket.blob(key)
            if blob.exists():
                blob.delete()

        await asyncio.to_thread(_del)

    async def exists(self, key: str) -> bool:
        def _exists() -> bool:
            return bool(self._bucket.blob(key).exists())

        return await asyncio.to_thread(_exists)


def build_object_store(settings: Settings) -> ObjectStore:
    if settings.object_store_kind == "local":
        return LocalObjectStore(settings.object_store_path)
    if settings.object_store_kind == "s3":
        return S3ObjectStore(
            bucket=settings.s3_bucket,
            endpoint_url=settings.s3_endpoint_url,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
        )
    if settings.object_store_kind == "gcs":
        return GCSObjectStore(bucket=settings.gcs_bucket, project_id=settings.gcs_project_id)
    raise ValueError(f"Unsupported OBJECT_STORE_KIND: {settings.object_store_kind}")
