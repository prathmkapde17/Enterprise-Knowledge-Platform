"""Embedding adapter enforcing configured model and vector dimension."""
from __future__ import annotations

from functools import lru_cache
from typing import Protocol

import numpy as np

from app.core.config import Settings
from lumen_rag.embeddings import FastEmbedEmbedder, HashingEmbedder, embed_query


class EmbeddingAdapter(Protocol):
    model_name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query_text(self, text: str) -> np.ndarray: ...


class ConfiguredHashingEmbedder:
    """Deterministic offline embedder matching `settings.embedding_dimension`."""

    def __init__(self, dim: int = 384) -> None:
        self.model_name = f"hashing-{dim}"
        self.dim = dim
        self._inner = HashingEmbedder(dim=dim)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.asarray(self._inner.embed(texts), dtype=np.float32)

    def embed_query_text(self, text: str) -> np.ndarray:
        return np.asarray(self._inner.embed([text])[0], dtype=np.float32)


class ConfiguredFastEmbedder:
    def __init__(self, model_name: str, expected_dim: int) -> None:
        self._inner = FastEmbedEmbedder(model_name=model_name)
        if self._inner.dim != expected_dim:
            raise ValueError(
                f"Embedding model '{model_name}' outputs {self._inner.dim} dims, "
                f"expected {expected_dim}."
            )
        self.model_name = model_name
        self.dim = self._inner.dim

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._inner.embed(texts)

    def embed_query_text(self, text: str) -> np.ndarray:
        return embed_query(self._inner, text)


class ConfiguredOpenAIEmbedder:
    def __init__(self, model_name: str, expected_dim: int, api_key: str, base_url: str | None) -> None:
        from openai import OpenAI

        if not api_key:
            raise RuntimeError("LLM_API_KEY / OPENAI_API_KEY is required for openai embeddings")
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self.model_name = model_name
        self.dim = expected_dim

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        resp = self._client.embeddings.create(model=self.model_name, input=texts)
        vecs = np.array([d.embedding for d in resp.data], dtype=np.float32)
        if vecs.shape[1] != self.dim:
            raise ValueError(f"Expected embedding dim {self.dim}, got {vecs.shape[1]}")
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return np.asarray(vecs / norms, dtype=np.float32)

    def embed_query_text(self, text: str) -> np.ndarray:
        return np.asarray(self.embed_documents([text])[0], dtype=np.float32)


@lru_cache(maxsize=4)
def _cached_fastembed(model_name: str, expected_dim: int) -> ConfiguredFastEmbedder:
    return ConfiguredFastEmbedder(model_name, expected_dim)


def build_embedder(settings: Settings) -> EmbeddingAdapter:
    if settings.embedding_provider == "hashing":
        return ConfiguredHashingEmbedder(dim=settings.embedding_dimension)
    if settings.embedding_provider == "fastembed":
        return _cached_fastembed(settings.embedding_model, settings.embedding_dimension)
    if settings.embedding_provider == "openai":
        return ConfiguredOpenAIEmbedder(
            model_name=settings.embedding_model,
            expected_dim=settings.embedding_dimension,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
        )
    raise ValueError(f"Unsupported EMBEDDING_PROVIDER: {settings.embedding_provider}")
