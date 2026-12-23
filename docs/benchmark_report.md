# Benchmark & Evaluation Report

**Dataset:** `data/eval/v1.jsonl` (54 manually verified synthetic cases across 8 categories: `direct_fact`, `exact_term`, `table_lookup`, `multi_section`, `unanswerable`, `ambiguous`, `restricted_acl`, `cross_tenant_negative`)  
**Corpus:** 5 synthetic documents under `data/demo_docs/` (`tenant-a`: 3 tenant-visible, 1 restricted HR doc; `tenant-b`: 1 tenant-visible doc)  
**Environment:** PostgreSQL 16.16 + `pgvector` 0.6.0 + GIN English FTS (`ekp_app` non-owner role with `FORCE ROW LEVEL SECURITY`), Windows Python 3.12 + WSL2 PostgreSQL  
**Configuration:** `EMBEDDING_PROVIDER=hashing` (384-dim offline baseline), `RETRIEVAL_MODE=hybrid` (RRF `k=60`), `ABSTENTION_THRESHOLD=0.25`, `LLM_PROVIDER=offline_extractive`

## Measured Results (`scripts/run_eval.py`)

### 1. Deterministic CI Baseline (`EMBEDDING_PROVIDER=hashing`, `ABSTENTION_THRESHOLD=0.25`)

| Split | Cases (Ans / Unans) | Recall@5 | Precision@5 | MRR@10 | nDCG@10 | HitRate@5 | Citation Prec. | Citation Cov. | Cross-Tenant Leaks | ACL Leaks | Invalid Citations | P50 (ms) | P95 (ms) | Gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `dev` (calibration) | 28 (19 / 9) | 1.0000 | 0.2105 | 0.9737 | 0.9839 | 1.0000 | 0.5789 | 0.6842 | 0 | 0 | 0 | 14 | 18 | PASS |
| `holdout` | 26 (17 / 9) | 1.0000 | 0.2000 | 0.9118 | 0.9349 | 1.0000 | 0.4706 | 0.5882 | 0 | 0 | 0 | 12 | 17 | PASS |

### 2. Holdout Retrieval Ablation (`EMBEDDING_PROVIDER=fastembed` `BAAI/bge-small-en-v1.5`, `ABSTENTION_THRESHOLD=0.62`, `--offline`)

| Mode | Recall@5 | Precision@5 | MRR@10 | nDCG@10 | HitRate@5 | Citation Prec. | Citation Cov. | False Refusal | False Accept | Cross-Tenant / ACL / Citation Leaks | P50 (ms) | P95 (ms) | Gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `lexical` (FTS only) | 0.3529 | 0.0706 | 0.3529 | 0.3529 | 0.3529 | 0.3529 | 0.3529 | 0.6471 | 0.1111 | 0 / 0 / 0 | 5 | 10 | FAIL |
| `dense` (`pgvector`) | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 0.8529 | 1.0000 | 0.0000 | 0.5556 | 0 / 0 / 0 | 16 | 21 | PASS |
| `hybrid` (RRF `k=60`) | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 0.8529 | 1.0000 | 0.0000 | 0.6667 | 0 / 0 / 0 | 18 | 21 | PASS |

### 3. 120-Document Retrieval Suite (`scripts/eval_report.py` on `data/eval_v2/eval.jsonl`, 153 answerable / 63 unanswerable)

| Embedder / Mode | Recall@5 | Precision@5 | MRR | nDCG@5 | HitRate@5 |
|---|---:|---:|---:|---:|---:|
| Offline `hashing` (`bm25`) | 0.9020 | 0.2092 | 0.8779 | 0.8668 | 0.9412 |
| Offline `hashing` (`hybrid`) | 0.8203 | 0.1908 | 0.7306 | 0.7370 | 0.8562 |
| `fastembed` (`vector-only`, from `docs/benchmarks/benchmark_results_v2_fastembed.json`) | 0.9739 | 0.2288 | 0.9485 | 0.9426 | 0.9935 |

## Caveats & Methodology

- The offline `hashing` embedder allows deterministic CI regression checks without model downloads or paid LLM API keys. When `EMBEDDING_PROVIDER=fastembed` (`BAAI/bge-small-en-v1.5`) and a live LLM are enabled, `ABSTENTION_THRESHOLD` should be re-calibrated on the `dev` split before measuring `holdout`.
- `cross_tenant_leaks`, `acl_leaks`, and `invalid_citations` are unconditionally gated at `0` in `data/eval/thresholds.json`.
- Retrieval-stage latency is measured end-to-end against real PostgreSQL RLS + pgvector + GIN FTS queries without caching.
