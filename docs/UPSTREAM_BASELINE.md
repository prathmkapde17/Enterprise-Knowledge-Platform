# Upstream Baseline Audit (`lumen-rag`)

**Milestone:** M0 — Upstream Baseline  
**Date:** 2026-12-21  
**Upstream URL:** https://github.com/WickTech/lumen-rag  
**Checked-out Commit SHA:** `69d115162643662f827c6cd0347f35f6ec1fadb9`  
**License:** MIT (`Copyright (c) 2026 Rishabh Verma` — preserved in `LICENSE`)  

---

## 1. Environment & Dependency Versions

- **Host OS:** Windows (`e:\Project 1`)
- **Python Runtime:** Python 3.12 (`.venv`, installed via `py -3.12 -m venv .venv`)
- **Package Installer:** `pip 26.3.1`, `uv 0.14.0`
- **Install Command Run:**
  ```powershell
  .\.venv\Scripts\python.exe -m pip install -e ".[dev,loaders]" uv
  ```
- **Key Installed Versions:**
  - `fastapi==0.168.4`, `starlette==1.11.2`, `uvicorn==0.58.0`, `pydantic==2.14.4`
  - `httpx==0.29.0`, `numpy==2.5.5`, `pypdf==7.4.2`, `python-docx==1.2.0`
  - `pytest==9.2.0`, `pytest-asyncio==1.5.0`, `ruff==0.17.0`
  - Note: Optional extras (`[embed]`, `[rerank]`, `[docling]`, `[reader]`, `[tracing]`, `[pgvector]`, `[answer-eval]`) were not installed during the initial M0 offline baseline.

---

## 2. Baseline Verification Results

### 2.1 Linter (`ruff`)
Command:
```powershell
.\.venv\Scripts\ruff.exe check lumen_rag tests
```
Result: **Passed** (`All checks passed!`).

### 2.2 Test Suite (`pytest`)
Command:
```powershell
.\.venv\Scripts\pytest.exe -q -rs
```
Result: **175 passed, 4 failed, 13 skipped** (in 11.30s).

**Failures (4 — all Windows-specific `NamedTemporaryFile` behavior in upstream `lumen_rag/api/app.py`):**
1. `tests/test_api_ingest_auth.py::test_key_set_requires_the_key[/ingest/upload]`
2. `tests/test_api_ingest_auth.py::test_local_without_key_is_open[/ingest/upload]`
3. `tests/test_api_ingest_auth.py::test_oversize_upload_is_413`
4. `tests/test_api_ingest_auth.py::test_too_many_files_is_rejected`

Root cause: `lumen_rag/api/app.py:_load_upload` opens `tempfile.NamedTemporaryFile(suffix=suffix, delete=True)` and passes `tmp.name` to `load_file(tmp.name)` before closing `tmp`. On Windows, an open `NamedTemporaryFile` holds an exclusive lock so reopening by path raises `PermissionError: [Errno 13] Permission denied`. In our `app/` layer, uploads will stream to object storage or closed temp files (`delete=False` with `try/finally` cleanup), avoiding this issue on both Windows and Linux.

**Skips (13 — expected due to missing optional extras / external services):**
- `tests/test_tracing.py`: 1 skipped (`opentelemetry.sdk` not installed)
- `tests/test_abstention.py`: 1 skipped (`fastembed` not installed)
- `tests/test_pgvector_store.py`: 10 skipped (`LUMEN_TEST_PG_DSN` not set; Docker daemon was stopped during M0)
- `tests/test_reader.py`: 1 skipped (`LUMEN_TEST_READER=1` not set; requires model download)

### 2.3 Benchmark (`scripts/benchmark.py --set v2`)
Command (run with default `hashing` embedder, offline):
```powershell
.\.venv\Scripts\python.exe scripts/benchmark.py --set v2
```
Measured output (`data/eval_v2/docs`, 120 docs, 216 questions):

| Configuration | recall@5 | precision@5 | MRR | nDCG@5 | hit rate | ms/query |
|---|---:|---:|---:|---:|---:|---:|
| vector-only | 0.74 | 0.17 | 0.69 | 0.69 | 0.78 | 0.6 |
| BM25 only | 0.90 | 0.21 | 0.88 | 0.87 | 0.94 | 0.4 |
| hybrid (BM25 + RRF) | 0.82 | 0.19 | 0.73 | 0.74 | 0.86 | 0.6 |

*(Restored `benchmark_results_v2.json` via `git checkout` after recording baseline so upstream files remain unmodified during M0.)*

---

## 3. Upstream Package & Architecture Map

### 3.1 Existing Modules (`lumen_rag/`)
- **Config (`lumen_rag/config.py`):** Dataclass `Settings` loading env vars (`OPENAI_API_KEY`, `LUMEN_EMBEDDER`, `LUMEN_FASTEMBED_MODEL`, `LUMEN_ABSTAIN_THRESHOLD`, `LUMEN_READER`, `LUMEN_RERANKER`, `LUMEN_DOCLING`, `LUMEN_TRACING`, `LUMEN_TRACE_CONTENT`, `LUMEN_STORE`, `LUMEN_PG_DSN`, `LUMEN_NAMESPACE`, `ADMIN_KEY`).
- **Ingestion:**
  - `lumen_rag/ingestion/loaders.py`: `.txt`, `.md`, `.html`/`.htm`, `.pdf` (`pypdf`), `.docx` (`python-docx`), `.pptx` / optional layout mode (`docling` via `export_to_markdown()`). Note: PDF loader joins pages with `"\n\n"` and drops per-page provenance!
  - `lumen_rag/ingestion/chunker.py`: Sentence-aware word window chunker (`chunk_size=120`, `overlap=20`).
  - `lumen_rag/ingestion/context.py`: Deterministic contextual headers (`Document: <title>. Section: <headings>.`) stored in `Chunk.metadata["context"]`.
  - `lumen_rag/ingestion/pipeline.py`: `ingest_documents()` orchestrating chunking, contextual headers, embedding, and `store.add()`.
- **Storage & Embeddings:**
  - `lumen_rag/store.py`: `Chunk(id, text, doc_id, metadata)`, `ScoredChunk(chunk, score)`, `Store` protocol, `VectorStore` (in-memory numpy + `.npy`/`chunks.json` persistence).
  - `lumen_rag/pgvector_store.py`: `PgVectorStore` using `psycopg` (`autocommit=True`), single table (`lumen_chunks`) with `namespace text NOT NULL`, exact scan by default (`index="none"`) or optional HNSW (`index="hnsw"`).
  - `lumen_rag/embeddings.py`: `HashingEmbedder` (512-dim), `FastEmbedEmbedder` (`BAAI/bge-small-en-v1.5`, 384-dim), `OpenAIEmbedder` (`text-embedding-3-small`, 1536-dim).
- **Retrieval & Reranking:**
  - `lumen_rag/retrieval/bm25.py`: In-memory `BM25Index` + `reciprocal_rank_fusion()` (`RRF_K = 60`).
  - `lumen_rag/retrieval/rerank.py`: `CrossEncoderReranker` via `fastembed.rerank.cross_encoder.TextCrossEncoder` (`BAAI/bge-reranker-base`).
  - `lumen_rag/retrieval/decompose.py`: Opt-in rule-based sub-query splitter.
  - `lumen_rag/retrieval/retriever.py`: `Retriever` supporting `vector`, `bm25`, `hybrid`, `retrieve_with_confidence()`.
- **Reader, LLM, Engine:**
  - `lumen_rag/reader.py`: `ExtractiveReader` (ONNX SQuAD 2.0 answerability scoring).
  - `lumen_rag/llm.py`: Grounded answering (`SYSTEM_PROMPT`, `_citations` returning `n`, `doc_id`, `source`, `context`, `score`), offline extractive fallback, `answer_async`, `answer_stream_async`.
  - `lumen_rag/engine.py`: `RagEngine` tying retrieval, abstention gates, and LLM together.
- **API & Tracing:**
  - `lumen_rag/api/app.py`: Single-tenant FastAPI app (`/`, `/demo`, `/health`, `/stats`, `/ingest`, `/ingest/upload`, `/ingest/sample`, `/reset`, `/eval`, `/query`, `/query/stream`) guarded only by static `X-Admin-Key` (`ADMIN_KEY`) on mutations; queries are unauthenticated.
  - `lumen_rag/api/ratelimit.py`: In-memory sliding-window rate limiter.
  - `lumen_rag/tracing.py`: OpenTelemetry span helpers (`lumen.query`, `lumen.retrieve`, `lumen.answer`) with `LUMEN_TRACE_CONTENT` privacy gate (`false` by default).
- **Evaluation:**
  - `lumen_rag/eval/metrics.py`, `harness.py`, `abstention.py`, `claims.py`, `evidence.py`, `answer_quality.py`.

---

## 4. Security & Multi-Tenancy Gap Analysis

1. **PgVector `namespace` is NOT Tenant RBAC:**
   - `PgVectorStore` partitions rows by a plain `namespace` string passed at construction time (`LUMEN_NAMESPACE`). There are no `users`, `tenants`, `tenant_memberships`, `document_access_grants`, JWT authentication, or PostgreSQL Row-Level Security (`ENABLE`/`FORCE ROW LEVEL SECURITY`) policies.
2. **In-Memory BM25 Leaks / Does Not Scale Across ACLs:**
   - `Retriever._get_bm25()` loads *all* `self.store.chunks()` into Python memory to build `BM25Index`. It cannot enforce per-user document-level ACLs (`restricted` vs `tenant` visibility) inside SQL before chunks reach the application/LLM.
   - **Decision:** Replace the multi-tenant lexical path with PostgreSQL full-text search (`tsvector` + GIN index + `websearch_to_tsquery` + `ts_rank_cd`) sharing the exact same SQL tenant + ACL predicates and RLS boundary as pgvector dense search.
3. **Ingestion Drops Page Provenance & Version Isolation:**
   - `load_pdf` concatenates pages into one string without per-page spans; `load_with_docling` exports flat Markdown only.
   - **Decision:** Build `app/ingestion/` using Docling's structured `DoclingDocument` blocks (preserving 1-based `page_start`/`page_end`, `section_path`, `table_id`, and table column headers) and immutable `document_versions` with atomic `current_version_id` activation.
4. **LLM Citation Validation & Untrusted-Data Boundary:**
   - Upstream `lumen_rag/llm.py` attaches citations from *all* passed-in chunks without parsing structured output or validating cited chunk IDs against an authorized context allowlist.
   - **Decision:** Build `app/llm/` with Pydantic `GroundedAnswer` validation, server-side citation ID resolution from PostgreSQL, and explicit prompt-injection separation.

---

## 5. Module Reuse Strategy

| Upstream Module | Decision | Rationale |
|---|---|---|
| `lumen_rag/embeddings.py` (`Embedder`, `FastEmbedEmbedder`, `HashingEmbedder`, `OpenAIEmbedder`, `embed_query`) | **Reuse** | Clean protocol + L2 normalization + query-side BGE encoding; wrap in `app/` with model/dimension version checks. |
| `lumen_rag/retrieval/bm25.py` (`reciprocal_rank_fusion`) | **Reuse / Adapt** | Reuse RRF algorithm concept (adapted to UUID chunk IDs + configurable channel weights). Replace `BM25Index` with PostgreSQL FTS for multi-tenant SQL path. |
| `lumen_rag/retrieval/rerank.py` (`CrossEncoderReranker`) | **Reuse** | Solid ONNX `fastembed` cross-encoder wrapper. |
| `lumen_rag/eval/metrics.py`, `abstention.py`, `claims.py` | **Reuse** | Well-tested IR metrics (`recall_at_k`, `precision_at_k`, `mrr`, `ndcg_at_k`, `hit_rate`) and dev/test AUROC/Youden-J abstention calibration. |
| `lumen_rag/reader.py` (`ExtractiveReader`) | **Reuse (Optional)** | Useful SQuAD 2.0 answerability gate when `LUMEN_READER` is configured. |
| `lumen_rag/tracing.py` | **Extend** | Reuse privacy-safe pattern (`content_attr`); build `app/telemetry/` with full `rag.query` and `document.ingest` span hierarchy + metrics. |
| `lumen_rag/ingestion/loaders.py`, `chunker.py`, `context.py` | **Extend / Wrap** | Keep simple text/HTML/MD fallbacks; build structured `Docling` block parser and parent/child + table-aware chunker in `app/ingestion/`. |
| `lumen_rag/pgvector_store.py`, `api/app.py`, `llm.py` | **Replace in `app/`** | Keep intact for upstream compatibility/tests, while `app/` implements tenant-scoped SQLAlchemy/asyncpg + RLS + JWT auth + FastAPI `/api/v1` + validated citations + worker queue. |
